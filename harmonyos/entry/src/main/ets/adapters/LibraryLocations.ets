import { fileIo as fs, fileShare } from '@kit.CoreFileKit';
import { LibraryRoot, replaceRoot } from '../core/Locations';
import { Track } from '../core/Library';
import { directoryKey, filePath } from './Files';
import { Settings } from './Settings';

function readPolicy(uri: string): fileShare.PolicyInfo[] {
  return [{ uri: uri, operationMode: fileShare.OperationMode.READ_MODE }];
}

async function readable(root: LibraryRoot): Promise<boolean> {
  try {
    return (await fs.access(filePath(root.uri), fs.AccessModeType.READ)) && (await directoryKey(root.uri)) === root.key;
  } catch (_) {
    return false;
  }
}

export function fromRoot(track: Track, root: LibraryRoot): boolean {
  return track.libraryUri === root.uri && track.libraryKey === root.key;
}

// Only the selected default is persisted. A retained URI is never used to
// identify a replacement volume, copy music, or set a conversion destination.
@ObservedV2
export class LibraryLocations {
  @Trace extendable: boolean = false;
  @Trace choiceError: string = '';
  @Trace choices: LibraryRoot[] = [];
  @Trace proposal?: LibraryRoot;
  @Trace missing?: LibraryRoot;
  @Trace disconnected: LibraryRoot[] = [];
  @Trace checking: boolean = false;
  @Trace reason: string = '';
  shouldPoll?: () => boolean;
  lost?: (root: LibraryRoot) => void;
  @Trace private watched: LibraryRoot[] = [];
  private timer: number = -1;
  private closed: boolean = false;
  private settings: Settings;

  constructor(settings: Settings) {
    this.settings = settings;
  }

  clearChoice(): void {
    this.proposal = undefined;
    this.choiceError = '';
    this.extendable = false;
    this.choices = [];
  }

  async identify(uri: string): Promise<LibraryRoot> {
    if (!uri.startsWith('file://')) throw new Error('需要系统授权的音乐库目录');
    const root = new LibraryRoot(uri, await directoryKey(uri));
    if (!await readable(root)) throw new Error('音乐库暂时不可读');
    return root;
  }

  private watch(root: LibraryRoot): void {
    if (this.closed) return;
    this.watched = replaceRoot(this.watched, root);
    this.disconnected = this.disconnected.filter((old: LibraryRoot) => old.uri !== root.uri);
    if (this.missing?.uri === root.uri) this.missing = undefined;
    if (this.timer === -1) {
      this.timer = setInterval(() => {
        if (this.shouldPoll?.() !== false) this.probe();
      }, 5000);
    }
  }

  private offline(root: LibraryRoot): void {
    if (this.closed) return;
    this.watched = this.watched.filter((other: LibraryRoot) => !other.matches(root));
    if (!this.watched.length) this.stopTimer();
    this.disconnected = replaceRoot(this.disconnected, root);
    if (!this.missing) {
      this.reason = '';
      this.missing = root;
    }
    this.settings.log('音乐库暂不可用 · 等待重新连接');
    this.lost?.(root);
  }

  connected(track: Track): boolean {
    return !track.libraryUri || this.watched.some((item: LibraryRoot) => fromRoot(track, item));
  }

  async probe(): Promise<void> {
    if (this.closed || this.checking || !this.watched.length) return;
    this.checking = true;
    try {
      for (const root of this.watched.slice()) {
        if (!await readable(root) && this.watched.includes(root)) this.offline(root);
      }
    } finally {
      this.checking = false;
    }
  }

  async reconnect(root: LibraryRoot): Promise<boolean> {
    if (this.closed) return false;
    try {
      if (this.settings.library?.matches(root)) await fileShare.activatePermission(readPolicy(root.uri));
      if (!await readable(root)) throw new Error('音乐库已离线或位置发生变化');
      this.watch(root);
      return !this.closed;
    } catch (_) {
      this.offline(root);
      this.reason = '仍无法确认原目录。请检查连接与权限，或重新选择音乐库。';
      return false;
    }
  }

  async use(root: LibraryRoot, remember: boolean): Promise<boolean> {
    if (this.closed) return false;
    if (!await readable(root)) {
      this.offline(root);
      return false;
    }
    const old = this.settings.library;
    if (remember) {
      const policy = readPolicy(root.uri);
      try {
        await fileShare.persistPermission(policy);
        await fileShare.activatePermission(policy);
        if (!await readable(root)) throw new Error('目录已变化');
      } catch (_) {
        if (!old || old.uri !== root.uri) await this.revoke(root);
        // The picker may still have a session-only grant.
        if (!await readable(root)) {
          this.offline(root);
          return false;
        }
        this.watch(root);
        return true;
      }
      if (this.closed) return false;
      this.settings.library = root;
      this.settings.save();
      if (old && old.uri !== root.uri) {
        await this.revoke(old);
        this.disconnected = this.disconnected.filter((item: LibraryRoot) => item.uri !== old.uri);
      }
      this.settings.log('默认音乐库已设置');
    }
    this.watch(root);
    return true;
  }

  private async revoke(root: LibraryRoot): Promise<void> {
    // The same directory might also be the separately chosen read/write output.
    if (this.settings.output === root.uri || this.settings.unavailableOutput === root.uri) return;
    try {
      const policy = readPolicy(root.uri);
      await fileShare.revokePermission(policy);
    } catch (_) {
      this.settings.log('请在系统设置中检查旧音乐库的授权');
    }
  }

  async forget(): Promise<void> {
    const root = this.settings.library;
    this.settings.library = undefined;
    this.settings.save();
    if (!root) return;
    this.disconnected = this.disconnected.filter((item: LibraryRoot) => item.uri !== root.uri);
    if (this.missing?.uri === root.uri) this.missing = undefined;
    await this.revoke(root);
  }

  private stopTimer(): void {
    if (this.timer !== -1) clearInterval(this.timer);
    this.timer = -1;
  }

  close(): void {
    this.closed = true;
    this.stopTimer();
    this.watched = [];
    this.lost = undefined;
    this.shouldPoll = undefined;
  }
}
