import { util } from '@kit.ArkTS';
import { BusinessError, deviceInfo } from '@kit.BasicServicesKit';
import { fileIo as fs, fileUri, hash } from '@kit.CoreFileKit';
import nativeAudio, { AudioInfo, JobOptions } from 'libworkbench.so';
import { BLOCK_SIZE, ServiceItem } from '../core/Catalog';
import { candidateRank, checkTrackLength, downloadFields, DownloadLayout, DownloadProof, ExportPlan } from '../core/DownloadPlan';
import { emptyEdits } from '../core/Library';
import { preset } from '../core/Profiles';
import { filePath, openFolder, openTrack, recheckOutput, releaseFile, walk } from './Files';
import { Settings } from './Settings';

// Only API 26 has passed create + unlink on a picked PC document directory.
// In particular, API 20 allows creating a file but refuses its cleanup.
export const PRIVATE_BUFFER: boolean = deviceInfo.sdkApiVersion < 26;

class OutputError extends Error {
  readonly storageFault: boolean = true;
  constructor(message: string) { super(message); }
}

export function delay(ms: number): Promise<void> {
  return new Promise<void>((done: () => void) => { setTimeout(done, ms); });
}

export async function readExact(fd: number, bytes: number): Promise<ArrayBuffer> {
  const data = new ArrayBuffer(bytes);
  let pos = 0;
  while (pos < bytes) {
    const part = pos === 0 ? data : new ArrayBuffer(bytes - pos);
    try {
      const count = await fs.read(fd, part);
      if (count <= 0 || count > bytes - pos) throw new Error('文件长度不符，请检查存储设备');
      if (pos) new Uint8Array(data).set(new Uint8Array(part, 0, count), pos);
      pos += count;
    } catch (error) {
      throw new Error('无法完整读取文件，请检查存储设备');
    }
  }
  return data;
}

export async function connectionData(uri: string): Promise<ArrayBuffer> {
  const file = await openTrack(uri);
  try {
    const info = await fs.stat(file.fd);
    if (!info.isFile() || info.size < 128 || info.size > 8192) throw new Error('请选择下载服务生成的连接文件');
    return await readExact(file.fd, info.size);
  } catch (error) {
    throw new Error('请选择可以读取的工作台下载服务连接文件');
  } finally {
    await releaseFile(file);
  }
}

export async function checksum(fd: number, size: number, check: () => void): Promise<string> {
  try {
    const sha = hash.createHash('sha256');
    const stamp = nativeAudio.fileStamp(fd);
    for (let start = 0; start < size; start += BLOCK_SIZE) {
      check();
      sha.update(await readExact(fd, Math.min(BLOCK_SIZE, size - start)));
    }
    check();
    if (nativeAudio.fileStamp(fd) !== stamp) throw new Error('校验期间文件已变化');
    return sha.digest().toLowerCase();
  } catch (error) {
    check();
    throw new Error('无法完成文件校验，请检查文件是否变化');
  }
}

export async function closeDescriptor(fd: number): Promise<void> {
  try { await fs.close(fd); } catch (_) { /* The descriptor has no persistent owner. */ }
}

// A batch shares a single read-only walk. Keep only in-memory filenames
// and sizes. Read the tags of possible matches through no-follow descriptors.
export class OutputIndex {
  private sizes: Map<number, string[]> = new Map<number, string[]>();
  private loaded: boolean = false;
  private count: number = 0;
  private notified: boolean = false;
  limited: boolean = false;

  partial(config: Settings): void {
    if (this.notified) return;
    this.notified = true;
    config.log('部分文件未能查重，无法确认的已有文件均保留');
  }

  release(): void {
    this.sizes.clear();
    this.loaded = false;
  }

  async paths(root: string, size: number, check: () => void): Promise<string[]> {
    if (!this.loaded) {
      const base = filePath(root).replace(/\/+$/, '') + '/';
      const stopped = (): boolean => {
        try { check(); } catch (_) { return true; }
        return this.count >= 10000;
      };
      this.sizes.clear();
      this.count = 0;
      const unreadable = await walk(root, stopped, async (uri: string, length: number): Promise<void> => {
        this.count++;
        const path = filePath(uri);
        if (length < 44 || !path.startsWith(base)) return;
        const names = this.sizes.get(length) ?? [];
        names.push(path.slice(base.length));
        this.sizes.set(length, names);
      });
      check();
      this.limited = unreadable > 0 || this.count >= 10000;
      this.loaded = true;
    }
    return this.sizes.get(size) ?? [];
  }
}

export class Product {
  readonly uri: string;
  readonly name: string;
  readonly stamp: string;
  readonly plan: ExportPlan;
  readonly sha: string;
  readonly bytes: number;
  private readonly root: string;
  private readonly identity: string;

  constructor(root: string, identity: string, name: string, stamp: string, plan: ExportPlan, sha: string, bytes: number) {
    this.root = root;
    this.identity = identity;
    this.uri = fileUri.getUriFromPath(filePath(root).replace(/\/+$/, '') + '/' + name);
    this.name = name;
    this.stamp = stamp;
    this.plan = plan;
    this.sha = sha;
    this.bytes = bytes;
  }

  async unchanged(check?: () => void): Promise<boolean> {
    let dir: fs.File | undefined;
    let fd = -1;
    try {
      dir = await openFolder(this.root);
      if (nativeAudio.directoryKey(dir.fd) !== this.identity) return false;
      fd = nativeAudio.downloadChild(dir.fd, filePath(this.root).replace(/\/+$/, ''), this.name);
      if (nativeAudio.fileStamp(fd) !== this.stamp) return false;
      if (!check) return true;
      return (await checksum(fd, this.bytes, check)) === this.sha && nativeAudio.fileStamp(fd) === this.stamp;
    } catch (_) {
      return false;
    } finally {
      if (fd >= 0) await closeDescriptor(fd);
      if (dir) await releaseFile(dir);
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

  private readonly layout: DownloadLayout;
  private readonly source: ServiceItem;
  private readonly expectedMs: number;
  readonly index: OutputIndex;

  constructor(cfg: Settings, source: ServiceItem, index: OutputIndex, expectedMs: number) {
    this.layout = new DownloadLayout(source, cfg.folderLayout);
    this.source = source;
    this.expectedMs = expectedMs;
    this.index = index;
    this.fill = cfg.fillAfterDownload ? downloadFields(source) : emptyEdits();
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
    try {
      let pos = 0;
      while (pos < data.byteLength) {
        const written = await fs.write(this.fd, pos ? data.slice(pos) : data);
        if (written < 1 || written > data.byteLength - pos) throw new Error('写入中断，请检查剩余空间');
        this.offset += written;
        pos += written;
      }
    } catch (error) {
      throw new OutputError('写入中断，请检查目录权限和剩余空间');
    }
    this.stage('check');
  }

  async flush(): Promise<void> {
    if (this.fd < 0) return;
    try {
      await fs.fsync(this.fd);
    } catch (error) {
      throw new OutputError('无法保存下载进度，请检查存储设备');
    }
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
    checkTrackLength(info.durationMs, this.expectedMs);
    this.info = info;
  }

  private proofKey(sha: string, plan: ExportPlan): string {
    try {
      const hashKey = hash.createHash('sha256');
      const text = this.identity + '\n' + sha + '\n' + plan.mode + '\n' + plan.rate.toString() + '\n' +
        plan.bits.toString() + '\n' + (plan.mode === 'flac' ? this.compression.toString() : '') + '\n' + plan.stem +
        (plan.mode === 'receive' ? '' : '\n' + JSON.stringify(this.fill));
      hashKey.update(new util.TextEncoder().encodeInto(text).buffer as ArrayBuffer);
      return hashKey.digest().toLowerCase();
    } catch (error) {
      throw new Error('无法生成查重记录，请稍后重试');
    }
  }

  private async product(plan: ExportPlan, name: string, check: () => void, expectedSize: number = 0,
    existingSha: string = ''): Promise<Product> {
    if (!this.dir) throw new Error('请检查输出目录');
    const fd = nativeAudio.downloadChild(this.dir.fd, this.path, name);
    try {
      const stamp = nativeAudio.fileStamp(fd);
      const st = await fs.stat(fd);
      if (!st.isFile() || st.size < 44 || st.size > 16 * 1024 * 1024 * 1024 ||
        (expectedSize > 0 && expectedSize !== st.size)) throw new Error('无法确认成品文件');
      const sha = await checksum(fd, st.size, check);
      // Older versions may have recorded a complete hash for a preview.
      // Inspect only the actual match before treating it as an existing song.
      if (this.expectedMs && existingSha === sha) {
        const info = await nativeAudio.inspect(fd);
        checkTrackLength(info.durationMs, this.expectedMs);
      }
      if (nativeAudio.fileStamp(fd) !== stamp) throw new Error('成品文件已更改');
      return new Product(this.destination, this.identity, name, stamp, plan, sha, st.size);
    } catch (error) {
      if ((error as BusinessError).code) throw new OutputError('读取成品失败，请检查所选磁盘');
      throw error as Error;
    } finally {
      await closeDescriptor(fd);
    }
  }

  private async candidate(name: string): Promise<number> {
    if (!this.dir) return 0;
    let fd = -1;
    try {
      fd = nativeAudio.downloadChild(this.dir.fd, this.path, name);
      const info = await nativeAudio.inspect(fd);
      return candidateRank(this.source, info.adamId, info.fields[1][0] ?? '', info.fields[0][0] ?? '');
    } catch (_) {
      return 0;
    } finally {
      if (fd >= 0) await closeDescriptor(fd);
    }
  }

  private async compare(plan: ExportPlan, name: string, sha: string, size: number,
    check: () => void): Promise<Product | undefined> {
    try {
      const product = await this.product(plan, name, check, size, sha);
      if (product.sha === sha && await product.unchanged()) return product;
    } catch (_) {
      check();
    }
    return undefined;
  }

  async duplicate(plan: ExportPlan, sha: string, check: () => void): Promise<Product | undefined> {
    const key = this.proofKey(sha, plan);
    const receipt = this.config.proofs.find((p: DownloadProof) => p.key === key);
    const expected = plan.mode === 'receive' ? sha : receipt?.sha;
    if (!expected) return undefined;
    const size = plan.mode === 'receive' ? this.source.bytes : (receipt?.bytes ?? 0);
    const target = this.layout.prefix + plan.name(receipt?.suffix ?? 1);
    const first = await this.compare(plan, target, expected, size, check);
    if (first || !size) return first;
    check();
    // A previous file may have been renamed or put into an album.
    const names = await this.index.paths(this.destination, size, check);
    if (this.index.limited || names.length > 64) this.index.partial(this.config);
    await this.checkOutput();
    const matchingId: string[] = [];
    const matchingName: string[] = [];
    const others: string[] = [];
    for (const name of names.slice(0, 64)) {
      if (name === target || !name.toLowerCase().endsWith(plan.ext)) continue;
      check();
      const rank = await this.candidate(name);
      if (rank === 2) matchingId.push(name);
      else if (rank === 1) matchingName.push(name);
      else others.push(name);
    }
    for (const name of matchingId.concat(matchingName, others)) {
      check();
      const found = await this.compare(plan, name, expected, size, check);
      if (found) return found;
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
      picture: -1, pictureStamp: '', delivery: true, artistFolder: this.layout.first, albumFolder: this.layout.second,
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
    const base = result.name.slice(this.layout.prefix.length);
    const match = / \((\d+)\)$/.exec(base.slice(plan.stem.length, -plan.ext.length));
    const suffix = match ? Number(match[1]) : 1;
    if (this.layout.prefix + plan.name(suffix) !== result.name || !await result.unchanged()) throw new Error('成品文件已变化');
    const key = this.proofKey(sha, plan);
    const receipt: DownloadProof = { key: key, sha: result.sha, suffix: suffix, bytes: result.bytes };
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
      await closeDescriptor(this.fd);
      this.fd = -1;
    }
    if (this.dir) await releaseFile(this.dir);
    this.dir = undefined;
    this.offset = 0;
    this.info = undefined;
    return clean;
  }
}
