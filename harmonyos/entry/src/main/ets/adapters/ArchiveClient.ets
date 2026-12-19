import { util } from '@kit.ArkTS';
import { BusinessError } from '@kit.BasicServicesKit';
import { fileIo as fs } from '@kit.CoreFileKit';
import nativeAudio from 'libworkbench.so';
import { ArchiveEntry, ArchiveSelection, archiveCounts, archiveQuery, archiveSelection, archiveSong } from '../core/Archive';
import { BLOCK_SIZE, EXPORT_TYPES, MAX_AUDIO, Reference, ServiceItem, ServicePage } from '../core/Catalog';
import { Track } from '../core/Library';
import { DownloadSource, RemoteTask } from './AMDLClient';
import { checksum, closeDescriptor, delay, readExact } from './DownloadFile';
import { filePath, openFolder, openTrack, releaseFile } from './Files';

export async function readReport(uri: string): Promise<ArchiveSelection> {
  const file = await openTrack(uri);
  try {
    const info = await fs.stat(file.fd);
    if (!info.isFile() || info.size < 2 || info.size > 16 * 1024 * 1024) {
      throw new Error('请选择不超过 16 MiB 的工作台任务报告或成品清单');
    }
    const data = await readExact(file.fd, info.size);
    return archiveSelection(util.TextDecoder.create('utf-8', { fatal: true }).decodeToString(new Uint8Array(data)));
  } catch (error) {
    if ((error as BusinessError).code) throw new Error('请检查报告是否完整且使用 UTF-8 编码');
    throw error as Error;
  } finally {
    await releaseFile(file);
  }
}

interface SourceFile {
  song: ServiceItem;
  name: string;
  stamp: string;
  sha: string;
}

function identifier(): string {
  return util.generateRandomUUID().replace(/-/g, '').toLowerCase();
}

// Open only explicitly named files relative to the folder descriptor. The
// shared native reader rejects symlinks and checks every parent component.
async function matchFile(dir: number, path: string, entry: ArchiveEntry, check: () => void,
  names: Set<string>): Promise<SourceFile | undefined> {
  for (const relative of entry.paths) {
    check();
    let fd = -1;
    try {
      fd = nativeAudio.downloadChild(dir, path, relative);
      if (names.has(relative)) return undefined;
      const stamp = nativeAudio.fileStamp(fd);
      const stat = await fs.stat(fd);
      if (!stat.isFile() || stat.size < 44 || stat.size > MAX_AUDIO) continue;
      if (await checksum(fd, stat.size, check) !== entry.sha) continue;
      if (fs.lseek(fd, 0) !== 0) continue;
      const info = await nativeAudio.inspect(fd);
      if (nativeAudio.fileStamp(fd) !== stamp || info.stamp !== stamp || info.size !== stat.size ||
        !EXPORT_TYPES.includes(info.format)) continue;
      const track = new Track('', relative.slice(relative.lastIndexOf('/') + 1), '', info);
      const song = archiveSong(entry, track, identifier());
      return { song: song, name: relative, stamp: stamp, sha: entry.sha };
    } catch (_) {
      check();
    } finally {
      if (fd >= 0) await closeDescriptor(fd);
    }
  }
  return undefined;
}

export class ArchiveClient implements DownloadSource {
  private folder: string;
  private path: string;
  private key: string = '';
  private closed: boolean = false;
  private files: Map<string, SourceFile> = new Map<string, SourceFile>();
  private songs: ServiceItem[] = [];

  constructor(folder: string) {
    this.folder = folder;
    this.path = filePath(folder).replace(/\/+$/, '');
  }

  get active(): boolean { return !this.closed && this.songs.length > 0; }

  async load(selection: ArchiveSelection, check: () => void, progress: (n: number) => void): Promise<number> {
    const directory = await openFolder(this.folder);
    try {
      this.key = nativeAudio.directoryKey(directory.fd);
      const names = new Set<string>();
      const entries = selection.entries;
      let last = 0;
      for (let i = 0; i < entries.length; i++) {
        check();
        if (Date.now() - last > 100) {
          last = Date.now();
          progress(i);
          await delay(1);
        }
        const file = await matchFile(directory.fd, this.path, entries[i], check, names);
        if (!file) continue;
        names.add(file.name);
        this.files.set(file.song.asset_id, file);
        this.songs.push(file.song);
      }
      check();
      if (!this.songs.length) throw new Error('没有找到校验一致的成品，请选择原输出目录或包含成品的子目录');
      return this.songs.length;
    } finally {
      await releaseFile(directory);
    }
  }

  close(): void {
    this.closed = true;
    this.files.clear();
    this.songs = [];
    this.key = '';
    this.folder = '';
    this.path = '';
  }

  async disconnect(): Promise<void> { this.close(); }

  async query(term: string, links: Reference[], kind: string, format: string, offset: number): Promise<ServicePage> {
    return archiveQuery(this.songs, term, links, kind, format, offset);
  }

  async availability(links: Reference[]): Promise<number[]> {
    return archiveCounts(this.songs, links);
  }

  private source(id: string): SourceFile {
    const file = this.files.get(id);
    if (!file || this.closed) throw new Error('本地成品目录已断开，请重新选择');
    return file;
  }

  private async open(file: SourceFile): Promise<number> {
    const directory = await openFolder(this.folder);
    try {
      if (this.closed || this.key !== nativeAudio.directoryKey(directory.fd)) {
        throw new Error('成品目录已更换，请重新选择');
      }
      const fd = nativeAudio.downloadChild(directory.fd, this.path, file.name);
      try {
        if (nativeAudio.fileStamp(fd) !== file.stamp) throw new Error('源文件已变化，请重新选择成品目录');
        return fd;
      } catch (error) {
        await closeDescriptor(fd);
        throw error as Error;
      }
    } finally {
      await releaseFile(directory);
    }
  }

  async create(file: ServiceItem, key: string): Promise<RemoteTask> {
    const src = this.source(file.asset_id);
    await closeDescriptor(await this.open(src));
    return {
      task_id: key.replace(/-/g, '').toLowerCase(), asset_id: file.asset_id, state: 'ready', size_bytes: file.bytes,
      prepared: file.bytes, sent: 0, sha256: src.sha, problem: ''
    };
  }

  async command(file: ServiceItem, task: RemoteTask, action: string): Promise<RemoteTask> {
    const src = this.source(file.asset_id);
    if (task.asset_id !== file.asset_id || task.sha256 !== src.sha) throw new Error('成品记录已变化');
    if (action === 'pause' && task.state === 'ready') task.state = 'paused';
    else if (action === 'resume' && task.state === 'paused') task.state = 'ready';
    else if (action === 'cancel') task.state = 'canceled';
    else if (action === 'verify' && task.sent === task.size_bytes) task.state = 'completed';
    else if (action !== 'progress') throw new Error('本地成品暂时无法继续，请重新核对文件');
    return task;
  }

  async block(task: RemoteTask, offset: number): Promise<ArrayBuffer> {
    const file = this.source(task.asset_id);
    if (task.state !== 'ready' || offset < 0 || offset >= file.song.bytes || offset > task.sent) {
      throw new Error('请重新读取本地成品');
    }
    // No source handle stays open between blocks or while paused. A remounted
    // directory with the same path must pass both identity checks on resume.
    const fd = await this.open(file);
    try {
      if (fs.lseek(fd, offset) !== offset) throw new Error('无法定位音频，请检查所选文件');
      const data = await readExact(fd, Math.min(BLOCK_SIZE, file.song.bytes - offset));
      if (nativeAudio.fileStamp(fd) !== file.stamp) throw new Error('源文件已变化，请重新选择成品目录');
      task.sent = offset + data.byteLength;
      return data;
    } catch (error) {
      if ((error as BusinessError).code) throw new Error('无法读取音频，请检查成品目录和存储设备');
      throw error as Error;
    } finally {
      await closeDescriptor(fd);
    }
  }
}
