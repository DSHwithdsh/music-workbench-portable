import { util } from '@kit.ArkTS';
import { hash } from '@kit.CoreFileKit';
import { BusinessError } from '@kit.BasicServicesKit';
import { Https, Reply } from 'mwbkit';
import { checkLocalEndpoint, Health, serviceHealth } from '../core/DesktopService';
import { availabilityCounts, BLOCK_SIZE, privateHost, Reference, ServiceItem, ServicePage, servicePage } from '../core/Catalog';

interface PublicIdentity { protocol: number; host: string; ca: string; pin: string; }
interface Capabilities extends Health { authorized_exports: boolean; assets: number; operations: string[]; }
interface Pair { pairing_code: string; }
interface Disconnected { closed: boolean; }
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
  desktopSession: boolean = false;
  disconnectConfirmed: boolean = false;
  private net: Https;
  private token: string = '';
  private expires: number = 0;
  private closed: boolean = false;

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
    this.net = new Https(info.ca, info.pin);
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
    this.net.close();
  }

  async disconnect(): Promise<void> {
    if (this.active) {
      // Bound the delay while closing a window on an unavailable network.
      const limit = setTimeout(() => this.close(), 1400);
      try {
        const result = JSON.parse(stringOf(await this.request('disconnect', true))) as Disconnected;
        this.disconnectConfirmed = result.closed === true;
      } catch (_) {
        this.disconnectConfirmed = false;
      } finally {
        clearTimeout(limit);
      }
    }
    this.close();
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
      result = await this.net.send('https://' + this.endpoint + '/api/v1/' + path, post, headers, payload, limit);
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

  async health(localOnly: boolean): Promise<Health> {
    if (localOnly) checkLocalEndpoint(this.endpoint);
    return serviceHealth(stringOf(await this.request('health', false)), this.endpoint, localOnly);
  }

  async pair(value: string, localOnly: boolean = false): Promise<number> {
    if (!/^\d{6}$/.test(value)) throw new Error('请输入六位配对码');
    const info = await this.health(localOnly);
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
      this.desktopSession = info.desktop_session === true;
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
