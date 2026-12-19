import { util } from '@kit.ArkTS';
import { BusinessError } from '@kit.BasicServicesKit';
import { hash } from '@kit.CoreFileKit';
import { http } from '@kit.NetworkKit';

const ROOT: string = 'https://127.0.0.1:17890/api/v1/';
export const BLOCK: number = 262144;
export const SHORT: string = '181cbd13fd9b81a812549fd49105952664c51432681294fda18a1590c6fdaed1';
export const LONG: string = 'a455807ccf8c5cac5ab6a45b218b38bdd2b15c39406afaa460945635c69d4c24';

interface Trust {
  protocol: number;
  ca: string;
  pin: string;
}

interface Health {
  service: string;
  protocol: number;
  block: number;
}

interface PairRequest { pairing_code: string; }
interface PairResponse { token: string; }
interface JobRequest { task_type: string; format: string; duration_sec: number; }
interface Receipt { received_bytes: number; verified_sha256: string; }
export interface Job {
  task_id: string;
  state: string;
  duration_sec: number;
  size_bytes: number;
  sha256: string;
  prepared: number;
}

function text(payload: ArrayBuffer): string {
  return util.TextDecoder.create('utf-8').decodeToString(new Uint8Array(payload));
}

function header(reply: http.HttpResponse, key: string): string {
  const fields = reply.header as Record<string, string>;
  for (const entry of Object.keys(fields)) {
    if (entry.toLowerCase() === key) return fields[entry];
  }
  return '';
}

export function validate(job: Job, seconds: number, id: string = ''): void {
  if (typeof job.task_id !== 'string' || !/^[0-9a-f]{32}$/.test(job.task_id) ||
    (id.length > 0 && job.task_id !== id) || job.duration_sec !== seconds ||
    (seconds !== 40 && seconds !== 180) || job.size_bytes !== 44 + 176400 * seconds ||
    !Number.isInteger(job.prepared) || job.prepared < 0 || job.prepared > job.size_bytes) {
    throw new Error('任务与合成规格不符');
  }
  if (job.state === 'preparing') return;
  if (job.prepared !== job.size_bytes || job.sha256 !== (seconds === 40 ? SHORT : LONG)) {
    throw new Error('音频摘要与本地样本不一致');
  }
}

export class Client {
  fingerprint: string;
  private trust: Trust;
  private token: string = '';
  private active?: http.HttpRequest;

  constructor(data: ArrayBuffer) {
    const info = JSON.parse(text(data)) as Trust;
    if (info.protocol !== 1 || typeof info.ca !== 'string' ||
      !/^-----BEGIN CERTIFICATE-----\n[A-Za-z0-9+/=\n]+\n-----END CERTIFICATE-----\n$/.test(info.ca) ||
      info.ca.length > 4096 || typeof info.pin !== 'string' || !/^[A-Za-z0-9+/]{43}=$/.test(info.pin)) {
      throw new Error('请选择本次生成的公开连接文件');
    }
    this.trust = info;
    const digest = hash.createHash('sha256');
    digest.update(data);
    this.fingerprint = digest.digest().slice(0, 20).toLowerCase();
  }

  close(): void {
    this.token = '';
    this.active?.destroy();
    this.active = undefined;
  }

  private async request(path: string, post: boolean, body: string = '', key: string = '',
    start: number = -1, last: number = -1, job?: Job): Promise<ArrayBuffer> {
    const fields: Record<string, string> = { 'Accept-Encoding': 'identity' };
    if (path !== 'health' && path !== 'pair') {
      if (this.token.length === 0) throw new Error('请先配对');
      fields['Authorization'] = 'Bearer ' + this.token;
    }
    if (body.length > 0) fields['Content-Type'] = 'application/json';
    if (key) fields['Idempotency-Key'] = key;
    if (job) {
      fields['Range'] = 'bytes=' + start.toString() + '-' + last.toString();
      fields['If-Match'] = '"' + job.sha256 + '"';
    }
    const pin: http.CertificatePinning = { publicKeyHash: this.trust.pin, hashAlgorithm: 'SHA-256' };
    const options: http.HttpRequestOptions = {
      method: post ? http.RequestMethod.POST : http.RequestMethod.GET, header: fields,
      caData: this.trust.ca, certificatePinning: pin, usingProxy: false, usingCache: false,
      maxRedirects: 0, usingProtocol: http.HttpProtocol.HTTP1_1, connectTimeout: 3500, readTimeout: 6500,
      maxLimit: job ? BLOCK + 1024 : 8192, expectDataType: http.HttpDataType.ARRAY_BUFFER
    };
    if (body) options.extraData = body;
    const request = http.createHttp();
    this.active = request;
    try {
      const reply = await request.request(ROOT + path, options);
      if (this.active !== request) throw new Error('已断开');
      const code = reply.responseCode;
      if (code === 401) throw new Error('配对码无效或会话已结束');
      if (code !== (job ? 206 : 200) && !(path === 'tasks' && code === 201)) {
        throw new Error('服务未接受请求 · HTTP ' + code.toString());
      }
      if (!(reply.result instanceof ArrayBuffer)) throw new Error('响应类型不符');
      const data = reply.result as ArrayBuffer;
      if (job) {
        const range = 'bytes ' + start.toString() + '-' + last.toString() + '/' + job.size_bytes.toString();
        if (data.byteLength !== last - start + 1 || header(reply, 'content-range') !== range ||
          header(reply, 'etag') !== fields['If-Match'] || header(reply, 'content-type') !== 'audio/wav') {
          throw new Error('分段长度、版本或格式不符');
        }
      }
      return data;
    } catch (err) {
      const problem = err as BusinessError;
      if (problem.code === 2300007) throw new Error('无法连接，请确认服务与端口转发');
      if (problem.code === 2300028) throw new Error('请求超时，请确认引擎是否处于冻结状态');
      if (problem.code === 2300060 || problem.code === 2300090) throw new Error('证书或公钥指纹不匹配');
      if (problem.code) throw new Error('网络错误 · ' + problem.code.toString());
      throw new Error(problem.message || '请求未完成');
    } finally {
      if (this.active === request) {
        request.destroy();
        this.active = undefined;
      }
    }
  }

  async pair(code: string): Promise<void> {
    if (!/^[0-9]{6}$/.test(code)) throw new Error('请输入终端中的六位配对码');
    const health = JSON.parse(text(await this.request('health', false))) as Health;
    if (health.service !== 'mwb-synthetic' || health.protocol !== 1 || health.block !== BLOCK) {
      throw new Error('服务或版本不符');
    }
    const body: PairRequest = { pairing_code: code };
    const reply = JSON.parse(text(await this.request('pair', true, JSON.stringify(body)))) as PairResponse;
    if (typeof reply.token !== 'string' || !/^[0-9a-f]{64}$/.test(reply.token)) throw new Error('配对未完成');
    this.token = reply.token;
  }

  async submit(seconds: number, key: string): Promise<Job> {
    const body: JobRequest = { task_type: 'synthetic', format: 'wav', duration_sec: seconds };
    const job = JSON.parse(text(await this.request('tasks', true, JSON.stringify(body), key))) as Job;
    validate(job, seconds);
    return job;
  }

  async control(job: Job, action: string = ''): Promise<Job> {
    const uri = 'tasks/' + job.task_id + (action ? '/' + action : '');
    const current = JSON.parse(text(await this.request(uri, !!action))) as Job;
    if (action === 'cancel' && current.state === 'canceled' && current.task_id === job.task_id) return current;
    validate(current, job.duration_sec, job.task_id);
    return current;
  }

  async block(job: Job, start: number): Promise<ArrayBuffer> {
    const last = Math.min(start + BLOCK, job.size_bytes) - 1;
    return this.request('tasks/' + job.task_id + '/artifact/download', false, '', '', start, last, job);
  }

  async ack(job: Job): Promise<void> {
    const body: Receipt = { received_bytes: job.size_bytes, verified_sha256: job.sha256 };
    const reply = JSON.parse(text(await this.request('tasks/' + job.task_id + '/artifact/ack',
      true, JSON.stringify(body)))) as Job;
    validate(reply, job.duration_sec, job.task_id);
    if (reply.state !== 'completed') throw new Error('服务端尚未确认收讫');
  }
}
