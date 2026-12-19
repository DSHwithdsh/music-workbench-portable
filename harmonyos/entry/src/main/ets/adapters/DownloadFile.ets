import { util } from '@kit.ArkTS';
import { deviceInfo } from '@kit.BasicServicesKit';
import { fileIo as fs, fileUri, hash } from '@kit.CoreFileKit';
import nativeAudio, { AudioInfo, JobOptions } from 'libworkbench.so';
import { BLOCK_SIZE, ServiceItem } from '../core/Catalog';
import { downloadFields, DownloadProof, ExportPlan } from '../core/DownloadPlan';
import { emptyEdits } from '../core/Library';
import { preset } from '../core/Profiles';
import { filePath, openFolder, openTrack, recheckOutput, releaseFile } from './Files';
import { Settings } from './Settings';

// Only API 26 has passed create + unlink on a picked PC document directory.
// In particular, API 20 allows creating a file but refuses its cleanup.
export const PRIVATE_BUFFER: boolean = deviceInfo.sdkApiVersion < 26;

export function delay(ms: number): Promise<void> {
  return new Promise<void>((done: () => void) => { setTimeout(done, ms); });
}

async function read(fd: number, bytes: number): Promise<ArrayBuffer> {
  const data = new ArrayBuffer(bytes);
  let pos = 0;
  while (pos < bytes) {
    const part = pos === 0 ? data : new ArrayBuffer(bytes - pos);
    const count = await fs.read(fd, part);
    if (count <= 0 || count > bytes - pos) throw new Error('文件长度不符，请检查存储设备');
    if (pos) new Uint8Array(data).set(new Uint8Array(part, 0, count), pos);
    pos += count;
  }
  return data;
}

export async function connectionData(uri: string): Promise<ArrayBuffer> {
  const file = await openTrack(uri);
  try {
    const info = await fs.stat(file.fd);
    if (!info.isFile() || info.size < 128 || info.size > 8192) throw new Error('请选择下载服务生成的连接文件');
    return await read(file.fd, info.size);
  } finally {
    await releaseFile(file);
  }
}

async function checksum(fd: number, size: number, check: () => void): Promise<string> {
  const sha = hash.createHash('sha256');
  const stamp = nativeAudio.fileStamp(fd);
  for (let start = 0; start < size; start += BLOCK_SIZE) {
    check();
    sha.update(await read(fd, Math.min(BLOCK_SIZE, size - start)));
  }
  check();
  if (nativeAudio.fileStamp(fd) !== stamp) throw new Error('校验期间文件已变化');
  return sha.digest().toLowerCase();
}

export class Product {
  readonly uri: string;
  readonly name: string;
  readonly stamp: string;
  readonly plan: ExportPlan;
  readonly sha: string;
  constructor(uri: string, name: string, stamp: string, plan: ExportPlan, sha: string) {
    this.uri = uri;
    this.name = name;
    this.stamp = stamp;
    this.plan = plan;
    this.sha = sha;
  }

  async unchanged(check?: () => void): Promise<boolean> {
    try {
      const f = await openTrack(this.uri);
      try {
        if (nativeAudio.fileStamp(f.fd) !== this.stamp) return false;
        if (!check) return true;
        const st = await fs.stat(f.fd);
        return st.isFile() && (await checksum(f.fd, st.size, check)) === this.sha &&
          nativeAudio.fileStamp(f.fd) === this.stamp;
      } finally {
        await releaseFile(f);
      }
    } catch (_) {
      return false;
    }
  }
}

// Keep a descriptor to the exclusive staging file across pause/retry. Never reopen a
// path supplied by the service, or resume from a filename found in the user's folder.
export class DownloadFile {
  readonly destination: string;
  readonly identity: string;
  readonly compression: number;
  private readonly config: Settings;
  private dir?: fs.File;
  private fd: number = -1;
  private task: string = '';
  private path: string = '';
  private info?: AudioInfo;
  offset: number = 0;
  published: string = '';

  private readonly fill: string[];

  constructor(cfg: Settings, source: ServiceItem) {
    this.fill = downloadFields(source);
    this.destination = cfg.output;
    this.identity = cfg.outputKey;
    this.compression = cfg.compression;
    this.config = cfg;
  }

  async checkOutput(): Promise<void> {
    const cfg = this.config;
    if (cfg.output !== this.destination || cfg.outputKey !== this.identity) {
      throw new Error('输出目录已变化，请重新选择歌曲');
    }
    await recheckOutput(this.destination, this.identity, cfg.remembered, cfg.verifiedGrant);
    if (!this.dir) {
      this.path = filePath(this.destination).replace(/\/+$/, '');
      this.dir = await openFolder(this.destination);
    }
    if (!this.path || nativeAudio.directoryKey(this.dir.fd) !== this.identity) throw new Error('输出目录已变化');
    if (this.fd >= 0) this.stage('check');
  }

  private stage(action: string, bytes: number = this.offset): number {
    if (!this.dir) throw new Error('输出目录不可用');
    return nativeAudio.downloadStage(this.dir.fd, this.path, this.task, this.fd, bytes,
      PRIVATE_BUFFER ? 'p-' + action : action);
  }

  async open(task: string, size: number, cache: string, check: () => void): Promise<void> {
    if (this.fd >= 0) {
      if (task !== this.task) throw new Error('任务已变化，请重新搜索');
      this.stage('check');
      return;
    }
    this.task = task;
    if (!PRIVATE_BUFFER) {
      this.fd = this.stage('open', size);
      return;
    }
    if (!this.dir) throw new Error('输出目录不可用');
    const folder = await openFolder(cache);
    try {
      check();
      this.fd = nativeAudio.downloadStage(this.dir.fd, this.path, this.task, folder.fd, size, 'scratch');
    } finally {
      await releaseFile(folder);
    }
  }

  async write(data: ArrayBuffer): Promise<void> {
    this.stage('check');
    let pos = 0;
    while (pos < data.byteLength) {
      const written = await fs.write(this.fd, pos ? data.slice(pos) : data);
      if (written < 1 || written > data.byteLength - pos) throw new Error('写入中断，请检查剩余空间');
      this.offset += written;
      pos += written;
    }
    this.stage('check');
  }

  async flush(): Promise<void> {
    if (this.fd < 0) return;
    await fs.fsync(this.fd);
    this.stage('check');
  }

  async verify(file: ServiceItem, expected: string, check: () => void): Promise<void> {
    if (this.offset !== file.bytes) throw new Error('下载不完整，请重试');
    await this.flush();
    this.stage('rewind');
    const stamp = nativeAudio.fileStamp(this.fd);
    const digest = await checksum(this.fd, this.offset, check);
    if (digest !== expected) throw new Error('下载的内容与来源不一致，请重试');
    this.stage('check');
    const info = await nativeAudio.inspect(this.fd);
    if (stamp !== info.stamp || info.size !== file.bytes || info.format !== file.format ||
      (file.sampleRate && file.sampleRate !== info.sampleRate) || (file.bitDepth && file.bitDepth !== info.bits) ||
      info.durationMs <= 0 || !info.channels) throw new Error('下载的音频与曲目信息不符');
    this.info = info;
  }

  private proofKey(sha: string, plan: ExportPlan): string {
    const hashKey = hash.createHash('sha256');
    const text = this.identity + '\n' + sha + '\n' + plan.mode + '\n' + plan.rate.toString() + '\n' +
      plan.bits.toString() + '\n' + (plan.mode === 'flac' ? this.compression.toString() : '') + '\n' + plan.stem +
      (plan.mode === 'receive' ? '' : '\n' + JSON.stringify(this.fill));
    hashKey.update(new util.TextEncoder().encodeInto(text).buffer as ArrayBuffer);
    return hashKey.digest().toLowerCase();
  }

  private async product(plan: ExportPlan, name: string, check: () => void): Promise<Product> {
    const uri = fileUri.getUriFromPath(this.path + '/' + name);
    const f = await openTrack(uri);
    try {
      const stamp = nativeAudio.fileStamp(f.fd);
      const st = await fs.stat(f.fd);
      if (!st.isFile() || st.size < 44 || st.size > 16 * 1024 * 1024 * 1024) throw new Error('无法确认成品文件');
      const sha = await checksum(f.fd, st.size, check);
      if (nativeAudio.fileStamp(f.fd) !== stamp) throw new Error('成品文件已更改');
      return new Product(uri, name, stamp, plan, sha);
    } finally {
      await releaseFile(f);
    }
  }

  async duplicate(plan: ExportPlan, sha: string, check: () => void): Promise<Product | undefined> {
    const key = this.proofKey(sha, plan);
    const receipt = this.config.proofs.find((p: DownloadProof) => p.key === key);
    if (!receipt && plan.mode !== 'receive') return undefined;
    try {
      const product = await this.product(plan, plan.name(receipt?.suffix ?? 1), check);
      const expected = plan.mode === 'receive' ? sha : receipt?.sha;
      if (product.sha === expected && await product.unchanged()) return product;
    } catch (_) {
      check();
    }
    return undefined;
  }

  async publish(plan: ExportPlan, sha: string, id: number, cache: string, check: () => void): Promise<Product> {
    const info = this.info;
    if (!this.dir || !info || this.published) throw new Error('请先确认已下载的文件');
    this.stage('check');
    if (plan.mode !== 'receive' && !preset(plan.mode).accepts(info, plan.rate, plan.bits)) {
      throw new Error('这首歌暂时无法按所选规格转码，请选择原文件');
    }
    const options: JobOptions = {
      stamp: info.stamp, mode: plan.mode, stem: plan.stem, compression: this.compression,
      sampleRate: plan.rate, bitDepth: plan.bits, edits: plan.mode === 'receive' ? emptyEdits() : this.fill,
      firstTick: -1, endTick: -1,
      picture: -1, pictureStamp: '', artistFolder: '', albumFolder: '',
      sourcePath: PRIVATE_BUFFER ? '' : this.path + '/MWB-' + this.task + '.part', destinationPath: this.path,
      libraryPath: '', libraryKey: ''
    };
    // Only transcodes require a second temporary file. Scratch files are anonymous and
    // closed by the native encoder on completion, error and cancellation.
    const scratch = plan.mode === 'receive' ? undefined : await openFolder(cache);
    try {
      check();
      this.published = await nativeAudio.run(this.fd, scratch?.fd ?? this.dir.fd, this.dir.fd, id, options);
    } finally {
      if (scratch) await releaseFile(scratch);
    }
    const result = await this.product(plan, this.published, () => {});
    if (plan.mode === 'receive' && result.sha !== sha) throw new Error('成品校验失败，请检查输出目录');
    const match = / \((\d+)\)$/.exec(result.name.slice(plan.stem.length, -plan.ext.length));
    const suffix = match ? Number(match[1]) : 1;
    if (plan.name(suffix) !== result.name || !await result.unchanged()) throw new Error('成品文件已变化');
    const key = this.proofKey(sha, plan);
    const receipt: DownloadProof = { key: key, sha: result.sha, suffix: suffix };
    this.config.proofs = [receipt].concat(this.config.proofs.filter((p: DownloadProof) => p.key !== key)).slice(0, 56);
    this.config.saveSoon();
    this.published = '';
    return result;
  }

  async release(): Promise<boolean> {
    let clean = true;
    if (this.fd >= 0) {
      try {
        if (!PRIVATE_BUFFER) this.stage('discard');
      } catch (_) {
        clean = false;
      }
      await fs.close(this.fd).catch(() => {});
      this.fd = -1;
    }
    if (this.dir) await releaseFile(this.dir);
    this.dir = undefined;
    this.offset = 0;
    this.info = undefined;
    return clean;
  }
}
