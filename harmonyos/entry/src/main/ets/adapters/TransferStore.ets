import { util } from '@kit.ArkTS';
import { fileIo as fs, fileUri, hash, statfs } from '@kit.CoreFileKit';
import { hilog } from '@kit.PerformanceAnalysisKit';
import nativeAudio from 'libworkbench.so';
import { Track } from '../core/Library';
import { shareSuffix } from '../core/Sharing';
import { directoryKey, filePath, openTrack, readTrack, releaseFile } from './Files';

const SLOT_NAME = /^mwb-(send|receive)-[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const RETENTION_MS = 30 * 60000;

// A picker grant to the library may not be re-granted to Share Kit. An
// explicit send creates one private file, never a grant for the source tree.
export class ShareCopy {
  readonly uri: string;
  private dir: string = '';

  constructor(dir: string, name: string) {
    this.uri = fileUri.getUriFromPath(dir + '/' + name);
    this.dir = dir;
  }

  discard(): void {
    if (!this.dir) return;
    const dir = this.dir;
    this.dir = '';
    removePrivate(dir);
  }

  submitted(): void {
    // show()/share() acknowledge handoff. Receivers may still need to open
    // the URI after the panel has closed.
    setTimeout(() => this.discard(), RETENTION_MS);
  }
}

async function removePrivate(dir: string): Promise<void> {
  try {
    const info = await fs.lstat(dir);
    if (info.isDirectory() && !info.isSymbolicLink()) await fs.rmdir(dir);
  } catch (_) {
    hilog.warn(0, 'MusicWorkbench', '分享缓存清理未完成，下次启动复查');
  }
}

export async function sweepShareCopies(cache: string): Promise<void> {
  try {
    const names = await fs.listFile(cache);
    for (const name of names) {
      if (!SLOT_NAME.test(name)) continue;
      if (name.startsWith('mwb-receive-')) {
        await removePrivate(cache + '/' + name);
        continue;
      }
      const dir = cache + '/' + name;
      const modified = (await fs.lstat(dir)).mtime * 1000;
      const delay = Math.max(0, Math.min(RETENTION_MS, modified + RETENTION_MS - Date.now()));
      if (delay > 0) setTimeout(() => { removePrivate(dir); }, delay);
      else await removePrivate(dir);
    }
  } catch (_) {
    hilog.warn(0, 'MusicWorkbench', '分享缓存暂时无法检查');
  }
}

export async function unchanged(item: Track): Promise<boolean> {
  if (!shareSuffix(item)) return false;
  try {
    if (item.libraryUri && await directoryKey(item.libraryUri) !== item.libraryKey) return false;
    const file = await openTrack(item.uri);
    try {
      return file.name === item.name && nativeAudio.fileStamp(file.fd) === item.info.stamp;
    } finally {
      await releaseFile(file);
    }
  } catch (_) {
    return false;
  }
}

export async function makeShareCopy(item: Track, cache: string, stopped: () => boolean): Promise<ShareCopy> {
  if (!cache || !shareSuffix(item) || stopped()) throw new Error('无法准备分享文件');
  const dir = cache + '/mwb-send-' + util.generateRandomUUID(true);
  try {
    if (await statfs.getFreeSize(cache) < item.info.size) throw new Error('内置暂存空间不足');
    await fs.mkdir(dir);
  } catch (_) {
    throw new Error('无法准备分享缓存');
  }
  try {
    const file = await openTrack(item.uri);
    const target = dir + '/' + item.name;
    try {
      if (file.name !== item.name || nativeAudio.fileStamp(file.fd) !== item.info.stamp) {
        throw new Error('文件已变化');
      }
      const stream = hash.createHash('sha256');
      const block = new ArrayBuffer(256 * 1024);
      const copy = await fs.open(target, fs.OpenMode.CREATE | fs.OpenMode.WRITE_ONLY | fs.OpenMode.NOFOLLOW);
      try {
        let remaining = item.info.size;
        while (remaining > 0) {
          if (stopped()) throw new Error('分享已取消');
          const count = await fs.read(file.fd, block, { length: Math.min(block.byteLength, remaining) });
          if (count <= 0) throw new Error('音频读取中断');
          const bytes = count === block.byteLength ? block : block.slice(0, count);
          stream.update(bytes);
          if (await fs.write(copy.fd, bytes) !== count) throw new Error('暂存写入中断');
          remaining -= count;
        }
      } finally {
        await releaseFile(copy);
      }
      if (stopped() || nativeAudio.fileStamp(file.fd) !== item.info.stamp ||
        (await hash.hash(target, 'sha256')).toLowerCase() !== stream.digest().toLowerCase()) {
        throw new Error('分享副本校验失败');
      }
    } finally {
      await releaseFile(file);
    }
    if (stopped() || !await unchanged(item)) throw new Error('原文件暂不可用');
    return new ShareCopy(dir, item.name);
  } catch (error) {
    await removePrivate(dir);
    throw error as Error;
  }
}

// Give the OS a new empty directory, never the entire cache or a library.
// Only open a local entry enumerated inside that directory. A callback URI
// by itself must not be allowed to name a file elsewhere.
export class InboxSlot {
  readonly uri: string;
  private dir: string;

  private constructor(dir: string) {
    this.dir = dir;
    this.uri = fileUri.getUriFromPath(dir);
  }

  static async create(cache: string): Promise<InboxSlot> {
    if (!cache) throw new Error('尚未准备接收目录');
    const dir = cache + '/mwb-receive-' + util.generateRandomUUID(true);
    try {
      await fs.mkdir(dir);
      return new InboxSlot(dir);
    } catch (_) {
      throw new Error('无法创建接收目录');
    }
  }

  async verify(uri: string): Promise<Track> {
    const dir = this.dir;
    if (!dir || !uri.startsWith('file://')) throw new Error('收到无效的分享数据');
    try {
      const parent = await fs.lstat(dir);
      if (!parent.isDirectory() || parent.isSymbolicLink()) throw new Error('无效的接收目录');
      const entries = await fs.listFile(dir, { listNum: 2 });
      if (entries.length !== 1 || !/^[^./\\][^/\\]*\.(wav|flac|mp3|m4a)$/i.test(entries[0])) {
        throw new Error('仅支持单个音频文件');
      }
      const path = dir + '/' + entries[0];
      if (filePath(uri) !== path) {
        throw new Error('接收路径无效');
      }
      const info = await fs.lstat(path);
      if (!info.isFile() || info.isSymbolicLink() || !info.size) throw new Error('未收到音频文件');
      const song = await readTrack(fileUri.getUriFromPath(path));
      if (!shareSuffix(song) || !await unchanged(song) || this.dir !== dir) throw new Error('文件类型不符');
      song.folder = '手机传入';
      song.temporary = true;
      return song;
    } catch (_) {
      throw new Error('接收到的文件或目录无法验证');
    }
  }

  discard(): void {
    if (!this.dir) return;
    const dir = this.dir;
    this.dir = '';
    removePrivate(dir);
  }
}
