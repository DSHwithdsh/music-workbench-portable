import { BusinessError } from '@kit.BasicServicesKit';
import { BLOCK_SIZE } from '../core/Catalog';
import { availableRange, bearer, HostedEntry, httpsBase } from '../core/Origin';
import { Https, Reply } from './Https';
import { IndexedSource } from './IndexedSource';
import { RemoteTask } from './AMDLClient';

export class HostedClient extends IndexedSource {
  private net: Https = new Https();
  private base: string;
  private token: string;
  private files: Map<string, HostedEntry> = new Map<string, HostedEntry>();

  constructor(address: string, token: string) {
    super();
    this.base = httpsBase(address);
    this.token = bearer(token);
  }

  close(): void {
    super.close();
    this.net.close();
    this.base = '';
    this.token = '';
    this.files.clear();
  }

  protected lookup(id: string): HostedEntry {
    const file = this.files.get(id);
    if (!file || this.closed) throw new Error('HTTPS 文件源已断开，请重新选择');
    return file;
  }

  private async fetch(file: HostedEntry, offset: number, probe: boolean): Promise<ArrayBuffer | undefined> {
    if (this.closed) throw new Error('已断开文件服务');
    const last = probe ? 0 : Math.min(file.song.bytes, offset + BLOCK_SIZE) - 1;
    const headers: Record<string, string> = {
      'Accept-Encoding': 'identity',
      'Range': 'bytes=' + offset.toString() + '-' + last.toString()
    };
    if (this.token) headers['Authorization'] = 'Bearer ' + this.token;
    let reply: Reply;
    try {
      // Leave room for a short HTTP error body without accepting a whole
      // file when the server ignores a range request.
      reply = await this.net.send(this.base + file.path, false, headers, '', last - offset + 1 + 4096);
    } catch (error) {
      const code = (error as BusinessError).code;
      if ([2300060, 2300090, 1007900060, 1007900090].includes(code)) {
        throw new Error('无法验证文件服务的 HTTPS 证书，请检查地址和系统信任设置');
      }
      throw new Error('无法读取文件服务，请检查网络、HTTPS 地址和分段支持后重试');
    }
    if (this.closed) throw new Error('已断开文件服务');
    return availableRange(reply.status, reply.range, reply.encoding, file.song.bytes, offset, last,
      reply.body.byteLength, probe) ? reply.body : undefined;
  }

  async load(files: HostedEntry[], check: () => void, progress: (n: number) => void): Promise<number> {
    let last = 0;
    for (let i = 0; i < files.length; i++) {
      check();
      if (Date.now() - last > 100) {
        progress(i);
        last = Date.now();
      }
      const file = files[i];
      if (!await this.fetch(file, 0, true)) continue;
      check();
      this.files.set(file.song.asset_id, file);
      this.songs.push(file.song);
    }
    check();
    if (!this.songs.length) throw new Error('未找到可下载的歌曲，请检查目录地址和访问权限');
    return this.songs.length;
  }

  async block(task: RemoteTask, offset: number): Promise<ArrayBuffer> {
    const file = this.lookup(task.asset_id);
    if (task.state !== 'ready' || !Number.isSafeInteger(offset) || offset < 0 || offset >= file.song.bytes ||
      offset > task.sent || file.sha !== task.sha256) throw new Error('请重新核对文件来源');
    const data = await this.fetch(file, offset, false);
    if (!data) throw new Error('文件已不可用，请重新核对来源');
    task.sent = offset + data.byteLength;
    return data;
  }
}
