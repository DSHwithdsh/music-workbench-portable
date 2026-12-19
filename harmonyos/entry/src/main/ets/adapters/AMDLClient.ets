import { util } from '@kit.ArkTS';
import { hash } from '@kit.CoreFileKit';
import { BusinessError, deviceInfo } from '@kit.BasicServicesKit';
import { http } from '@kit.NetworkKit';
import { rcp } from '@kit.RemoteCommunicationKit';
import { availabilityCounts, BLOCK_SIZE, privateHost, Reference, ServiceItem, ServicePage, servicePage } from '../core/Catalog';

interface PublicIdentity { protocol: number; host: string; ca: string; pin: string; }
interface Health { service: string; protocol: number; block: number; }
interface Capabilities extends Health { authorized_exports: boolean; assets: number; operations: string[]; }
interface Pair { pairing_code: string; }
interface Session { token: string; expires_in: number; }
interface JobBody { asset_id: string; }
interface Selection { links: Reference[]; }
interface Query { term: string; links: Reference[]; kind: string; format: string; offset: number; }
interface Proof { verified_sha256: string; received_bytes: number; }

export interface RemoteTask {
  task_id: string;
  asset_id: string;
  state: string;
  size_bytes: number;
  prepared: number;
  sent: number;
  sha256: string;
  problem: string;
}

class Reply {
  status: number;
  body: ArrayBuffer;
  range: string;
  tag: string;
  type: string;
  constructor(status: number, body: ArrayBuffer, range: string, tag: string, type: string) {
    this.status = status;
    this.body = body;
    this.range = range;
    this.tag = tag;
    this.type = type;
  }
}

function field(headers: Record<string, string>, name: string): string {
  for (const key of Object.keys(headers)) {
    if (key.toLowerCase() === name && typeof headers[key] === 'string') return headers[key];
  }
  return '';
}
function single(value: string | string[] | undefined): string {
  return typeof value === 'string' ? value : (value && value.length === 1 ? value[0] : '');
}
function stringOf(payload: ArrayBuffer): string {
  return util.TextDecoder.create('utf-8').decodeToString(new Uint8Array(payload));
}

export function checkTask(t: RemoteTask, file: ServiceItem, previous?: RemoteTask): void {
  if (!t || typeof t.task_id !== 'string' || !/^[a-f0-9]{32}$/.test(t.task_id) || t.asset_id !== file.asset_id ||
    t.size_bytes !== file.bytes || !['preparing', 'ready', 'failed', 'paused', 'canceled', 'completed'].includes(t.state) ||
    !Number.isSafeInteger(t.prepared) || t.prepared < 0 || t.prepared > file.bytes ||
    !Number.isSafeInteger(t.sent) || t.sent < 0 || t.sent > file.bytes ||
    (previous && (previous.task_id !== t.task_id || (!!previous.sha256 && previous.sha256 !== t.sha256)))) {
    throw new Error('服务返回了另一项任务，请重新搜索');
  }
  if (['ready', 'paused', 'completed'].includes(t.state) &&
    (t.prepared !== file.bytes || typeof t.sha256 !== 'string' || !/^[a-f0-9]{64}$/.test(t.sha256))) {
    throw new Error('文件信息不完整，请重新搜索');
  }
}

// The same queue and media checks serve both the HTTPS client and local, verified exports.
export interface DownloadSource {
  readonly active: boolean;
  close(): void;
  disconnect(): Promise<void>;
  query(term: string, links: Reference[], kind: string, format: string, offset: number): Promise<ServicePage>;
  availability(links: Reference[]): Promise<number[]>;
  create(file: ServiceItem, key: string): Promise<RemoteTask>;
  command(file: ServiceItem, previous: RemoteTask, action: string): Promise<RemoteTask>;
  block(task: RemoteTask, offset: number): Promise<ArrayBuffer>;
}

// Per-session network state. No automatic discovery, OS certificate installation or persisted tokens.
export class AMDLClient implements DownloadSource {
  readonly endpoint: string;
  readonly fingerprint: string;
  private trust: PublicIdentity;
  private token: string = '';
  private expires: number = 0;
  private closed: boolean = false;
  private calls: Set<http.HttpRequest> = new Set<http.HttpRequest>();
  private legacy?: rcp.Session;

  constructor(data: ArrayBuffer) {
    let info: PublicIdentity;
    try {
      info = JSON.parse(stringOf(data)) as PublicIdentity;
    } catch (_) {
      throw new Error('无法读取连接文件，请重新选择');
    }
    if (!info || info.protocol !== 2 || !privateHost(info.host) || typeof info.ca !== 'string' ||
      !/^-----BEGIN CERTIFICATE-----\n[A-Za-z0-9+/=\n]+\n-----END CERTIFICATE-----\n$/.test(info.ca) ||
      info.ca.length > 4096 || typeof info.pin !== 'string' || !/^[A-Za-z0-9+/]{43}=$/.test(info.pin)) {
      throw new Error('请选择 Music 工作台下载服务生成的连接文件');
    }
    this.trust = info;
    this.endpoint = info.host + ':17890';
    const digest = hash.createHash('sha256');
    digest.update(data);
    this.fingerprint = digest.digest().slice(0, 20).toLowerCase();
  }

  get active(): boolean {
    return !this.closed && this.token.length === 64 && this.expires > Date.now();
  }

  close(): void {
    this.closed = true;
    this.token = '';
    this.expires = 0;
    this.calls.forEach((req: http.HttpRequest) => { req.destroy(); });
    this.calls.clear();
    this.legacy?.close();
    this.legacy = undefined;
  }

  async disconnect(): Promise<void> {
    if (this.active) {
      // Bound the delay while closing a window on an unavailable network.
      const limit = setTimeout(() => this.close(), 1400);
      try {
        await this.request('disconnect', true).catch(() => {});
      } finally {
        clearTimeout(limit);
      }
    }
    this.close();
  }

  // maxRedirects first appeared in net.http at API 23. On older PCs RCP
  // explicitly disables redirects instead of silently dropping that option.
  private async earlier(url: string, post: boolean, headers: Record<string, string>, body: string): Promise<Reply> {
    if (!canIUse('SystemCapability.Collaboration.RemoteCommunication')) {
      throw new Error('当前系统缺少安全连接组件，请升级系统');
    }
    try {
      if (!this.legacy) this.legacy = rcp.createSession();
      const config: rcp.Configuration = {
        transfer: { autoRedirect: false, timeout: { connectMs: 4000, transferMs: 16000 } },
        proxy: 'no-proxy',
        security: {
          remoteValidation: { content: this.trust.ca },
          certificatePinning: { kind: 'public-key', publicKeyHash: this.trust.pin, hashAlgorithm: 'SHA-256' }
        }
      };
      const fields: rcp.RequestHeaders = {};
      for (const key of Object.keys(headers)) fields[key] = headers[key];
      const req = new rcp.Request(url, post ? 'POST' : 'GET', fields, body || undefined, undefined, undefined, config);
      const reply = await this.legacy.fetch(req);
      return new Reply(reply.statusCode, reply.body ?? new ArrayBuffer(0), single(reply.headers['content-range']),
        single(reply.headers['etag']), single(reply.headers['content-type']));
    } catch (error) {
      if (this.closed) throw new Error('连接已结束');
      throw error as Error;
    }
  }

  private async send(url: string, post: boolean, headers: Record<string, string>, body: string, limit: number): Promise<Reply> {
    if (deviceInfo.sdkApiVersion < 23) return this.earlier(url, post, headers, body);
    const options: http.HttpRequestOptions = {
      method: post ? http.RequestMethod.POST : http.RequestMethod.GET, header: headers,
      caData: this.trust.ca, certificatePinning: { publicKeyHash: this.trust.pin, hashAlgorithm: 'SHA-256' },
      usingCache: false, usingProxy: false, usingProtocol: http.HttpProtocol.HTTP1_1,
      connectTimeout: 4000, readTimeout: 16000, maxLimit: limit, expectDataType: http.HttpDataType.ARRAY_BUFFER
    };
    if (deviceInfo.sdkApiVersion >= 23) options.maxRedirects = 0;
    if (body) options.extraData = body;
    const req = http.createHttp();
    this.calls.add(req);
    try {
      const response = await req.request(url, options);
      const names = response.header as Record<string, string>;
      const bytes = response.result instanceof ArrayBuffer ? response.result as ArrayBuffer : new ArrayBuffer(0);
      return new Reply(response.responseCode, bytes, field(names, 'content-range'), field(names, 'etag'),
        field(names, 'content-type'));
    } catch (error) {
      if (this.closed) throw new Error('连接已结束');
      throw error as Error;
    } finally {
      if (this.calls.delete(req)) req.destroy();
    }
  }

  private async request(path: string, post: boolean, payload: string = '', key: string = '',
    remote?: RemoteTask, offset: number = 0): Promise<ArrayBuffer> {
    if (this.closed) throw new Error('已断开连接');
    const headers: Record<string, string> = { 'Accept-Encoding': 'identity' };
    if (path !== 'pair' && path !== 'health') {
      if (!this.active) throw new Error('连接已过期，请重新配对');
      headers['Authorization'] = 'Bearer ' + this.token;
    }
    if (payload) headers['Content-Type'] = 'application/json';
    if (key) headers['Idempotency-Key'] = key;
    const last = remote ? Math.min(remote.size_bytes, offset + BLOCK_SIZE) - 1 : 0;
    if (remote) {
      headers['Range'] = 'bytes=' + offset.toString() + '-' + last.toString();
      headers['If-Match'] = '"' + remote.sha256 + '"';
    }
    const limit = remote ? BLOCK_SIZE + 1024 : 512 * 1024;
    let result: Reply;
    try {
      result = await this.send('https://' + this.endpoint + '/api/v1/' + path, post, headers, payload, limit);
    } catch (err) {
      const code = (err as BusinessError).code;
      if ([2300060, 2300090, 1007900060, 1007900090].includes(code)) throw new Error('证书或公钥不匹配，请重新选择连接文件');
      if ([2300028, 1007900028].includes(code)) throw new Error('服务响应超时，请检查连接后重试');
      throw new Error('连接不上下载服务，请检查服务是否在运行');
    }
    if (this.closed) throw new Error('已断开连接');
    const status = result.status;
    if (status === 401) {
      this.token = '';
      throw new Error(path === 'pair' ? '配对码错误或已过期，请查看服务端最新的配对码' : '连接已过期，请重新配对');
    }
    if (status === 403) throw new Error('来源未提供这首歌的文件');
    if (status === 404) throw new Error('服务上找不到此项，请重新搜索');
    if (status === 409 || status === 412) throw new Error('任务或文件有变化，请重试');
    if (status === 429) throw new Error('服务任务过多，请稍后重试');
    if (status === 502) throw new Error('音乐来源暂时没有返回文件，请重试');
    if (status !== (remote ? 206 : 200) && !(path === 'tasks' && status === 201)) {
      throw new Error('下载服务暂不可用 · ' + status.toString());
    }
    if (result.body.byteLength > limit) throw new Error('服务返回内容过大');
    if (remote) {
      const range = 'bytes ' + offset.toString() + '-' + last.toString() + '/' + remote.size_bytes.toString();
      if (result.body.byteLength !== last - offset + 1 || result.range !== range ||
        result.tag !== headers['If-Match'] || result.type !== 'application/octet-stream') {
        throw new Error('下载内容和进度不一致，已停止写入');
      }
    } else if (result.type.split(';')[0].toLowerCase() !== 'application/json') throw new Error('服务响应格式不正确');
    return result.body;
  }

  async pair(value: string): Promise<number> {
    if (!/^\d{6}$/.test(value)) throw new Error('请输入六位配对码');
    const info = JSON.parse(stringOf(await this.request('health', false))) as Health;
    if (info.service !== 'musicworkbench-amdl' || info.protocol !== 2 || info.block !== BLOCK_SIZE) {
      throw new Error('此服务与当前版本不兼容');
    }
    const pair: Pair = { pairing_code: value };
    const auth = JSON.parse(stringOf(await this.request('pair', true, JSON.stringify(pair)))) as Session;
    if (typeof auth.token !== 'string' || !/^[a-f0-9]{64}$/.test(auth.token) ||
      !Number.isInteger(auth.expires_in) || auth.expires_in < 1 || auth.expires_in > 7200) throw new Error('配对未完成');
    this.token = auth.token;
    this.expires = Date.now() + auth.expires_in * 1000;
    try {
      const caps = JSON.parse(stringOf(await this.request('capabilities', false))) as Capabilities;
      if (caps.service !== info.service || caps.protocol !== 2 || caps.block !== BLOCK_SIZE ||
        caps.authorized_exports !== true || !Number.isInteger(caps.assets) || caps.assets < 0 || caps.assets > 10000 ||
        !Array.isArray(caps.operations) || !['search', 'metadata', 'availability', 'tasks', 'progress', 'pause', 'resume', 'cancel',
          'retry', 'artifacts', 'verify'].every((op: string) => caps.operations.includes(op))) {
        throw new Error('当前服务缺少下载功能');
      }
      return caps.assets;
    } catch (e) {
      await this.request('disconnect', true).catch(() => {});
      this.token = '';
      throw new Error('服务能力检查失败，请重新配对');
    }
  }

  async query(term: string, links: Reference[], kind: string, format: string, offset: number): Promise<ServicePage> {
    const q: Query = { term: term, links: links, kind: kind, format: format, offset: offset };
    const page = servicePage(stringOf(await this.request(links.length ? 'metadata' : 'search', true, JSON.stringify(q))),
      offset, links);
    if (format && page.items.some((file: ServiceItem) => file.format !== format)) throw new Error('音源格式与选择不符');
    return page;
  }

  async availability(links: Reference[]): Promise<number[]> {
    const query: Selection = { links: links };
    return availabilityCounts(stringOf(await this.request('availability', true, JSON.stringify(query))), links.length);
  }

  async create(file: ServiceItem, key: string): Promise<RemoteTask> {
    const body: JobBody = { asset_id: file.asset_id };
    const task = JSON.parse(stringOf(await this.request('tasks', true, JSON.stringify(body), key))) as RemoteTask;
    checkTask(task, file);
    return task;
  }

  async command(file: ServiceItem, previous: RemoteTask, action: string = 'progress'): Promise<RemoteTask> {
    const proof: Proof = { received_bytes: file.bytes, verified_sha256: previous.sha256 };
    const reply = await this.request('tasks/' + previous.task_id + '/' + action, action !== 'progress',
      action === 'verify' ? JSON.stringify(proof) : '');
    const task = JSON.parse(stringOf(reply)) as RemoteTask;
    checkTask(task, file, previous);
    return task;
  }

  async block(task: RemoteTask, offset: number): Promise<ArrayBuffer> {
    return this.request('tasks/' + task.task_id + '/artifacts', false, '', '', task, offset);
  }
}
