import { util } from '@kit.ArkTS';
import { ArchiveSelection, hostedCatalogue } from '../core/Archive';
import { BusinessError } from '@kit.BasicServicesKit';
import { BLOCK_SIZE } from '../core/Catalog';
import { availableRange, bearer, checkCatalogueReply, HostedEntry, MAX_CATALOGUE_BYTES } from '../core/Origin';
import { Https, Reply, httpsBase, httpsFile } from 'mwbkit';
import { IndexedSource } from './IndexedSource';
import { RemoteTask } from './AMDLClient';

export class HostedClient extends IndexedSource {
  private net: Https = new Https();
  private catalogueFile: string = '';
  private base: string;
  private token: string;
  private files: Map<string, HostedEntry> = new Map<string, HostedEntry>();

  constructor(address: string, token: string, fromLink: boolean = false) {
    super();
    if (fromLink) {
      const url = httpsFile(address, '.json');
      const split = url.lastIndexOf('/') + 1;
      this.base = url.slice(0, split);
      this.catalogueFile = url.slice(split);
    } else {
      this.base = httpsBase(address);
    }
    this.token = bearer(token);
  }

  close(): void {
    super.close();
    this.net.close();
    this.base = '';
    this.catalogueFile = '';
    this.token = '';
    this.files.clear();
  }

  protected lookup(id: string): HostedEntry {
    const file = this.files.get(id);
    if (!file || this.closed) throw new Error('HTTPS 文件源已断开，请重新选择');
    return file;
  }

  private async request(path: string, headers: Record<string, string>, limit: number): Promise<Reply> {
    if (this.closed) throw new Error('已断开文件服务');
    if (this.token) headers['Authorization'] = 'Bearer ' + this.token;
    let reply: Reply;
    try {
      reply = await this.net.send(this.base + path, false, headers, '', limit);
    } catch (error) {
      const code = (error as BusinessError).code;
      if ([2300060, 2300090, 1007900060, 1007900090].includes(code)) {
        throw new Error('无法验证文件服务的 HTTPS 证书，请检查地址和系统信任设置');
      }
      if (path === this.catalogueFile) throw new Error('无法读取在线清单，请检查网络、地址和 2 MiB 大小限制');
      throw new Error('无法读取文件服务，请检查网络、HTTPS 地址和分段支持后重试');
    }
    if (this.closed) throw new Error('已断开文件服务');
    return reply;
  }

  async catalogue(): Promise<ArchiveSelection> {
    if (!this.catalogueFile) throw new Error('请填写清单链接');
    const response = await this.request(this.catalogueFile, { 'Accept-Encoding': 'identity' }, MAX_CATALOGUE_BYTES);
    checkCatalogueReply(response.status, response.type, response.encoding, response.body.byteLength);
    let text: string;
    try {
      text = util.TextDecoder.create('utf-8', { fatal: true }).decodeToString(new Uint8Array(response.body));
    } catch (_) {
      throw new Error('请使用 UTF-8 编码的在线清单');
    }
    return hostedCatalogue(text);
  }

  private async fetch(file: HostedEntry, offset: number, probe: boolean): Promise<ArrayBuffer | undefined> {
    if (this.closed) throw new Error('已断开文件服务');
    const last = probe ? 0 : Math.min(file.song.bytes, offset + BLOCK_SIZE) - 1;
    const headers: Record<string, string> = {
      'Accept-Encoding': 'identity',
      'Range': 'bytes=' + offset.toString() + '-' + last.toString()
    };
    // Allow a small error response while bounding a server that ignores Range.
    const reply = await this.request(file.path, headers, last - offset + 1 + 4096);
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
