import { common } from '@kit.AbilityKit';
import { window } from '@kit.ArkUI';
import { uniformTypeDescriptor } from '@kit.ArkData';
import { BusinessError, deviceInfo, systemDateTime } from '@kit.BasicServicesKit';
import { harmonyShare, systemShare } from '@kit.ShareKit';
import { makeShareCopy, ShareCopy, unchanged } from './TransferStore';
import { Track } from '../core/Library';
import { insideShareCard, shareSuffix, TapPermit, TAP_LIFETIME_MS } from '../core/Sharing';
import { errorCode } from './Files';
import { Lifecycle } from './Lifecycle';
import { Settings } from './Settings';

function now(): number {
  return systemDateTime.getUptime(systemDateTime.TimeType.STARTUP);
}

function typeFor(item: Track): string {
  const suffix = shareSuffix(item);
  if (suffix === '.wav') return uniformTypeDescriptor.UniformDataType.WAVEFORM_AUDIO;
  if (suffix === '.flac') return uniformTypeDescriptor.UniformDataType.FLAC;
  if (suffix === '.mp3') return uniformTypeDescriptor.UniformDataType.MP3;
  if (suffix === '.m4a') return uniformTypeDescriptor.UniformDataType.MPEG_4_AUDIO;
  throw new Error('请重新选择本地音频');
}

function dataFor(item: Track, copy: ShareCopy): systemShare.SharedData {
  return new systemShare.SharedData({ utd: typeFor(item), uri: copy.uri, title: item.name });
}

function touchedCard(target: harmonyShare.SharableTarget, main: window.Window): boolean {
  if (deviceInfo.sdkApiVersion < 26) return true;
  if (deviceInfo.apiAvailable('26.0.0')) {
    // Ordinary file sharing is window-scoped. Some peer combinations do not
    // report coordinates. When one is supplied it must hit the visible card.
    try {
      const point = target.getInfo().coordinate;
      if (!point) return true;
      const rect = main.getUIContext().getComponentUtils().getRectangleById('songShareCard');
      return insideShareCard(point.screenX, point.screenY, rect.screenOffset.x, rect.screenOffset.y,
        rect.size.width, rect.size.height);
    } catch (_) {
      return false;
    }
  }
  return true;
}

class Registration {
  readonly options: harmonyShare.SendCapabilityRegistry;
  readonly callback: (target: harmonyShare.SharableTarget) => void;
  readonly permit: TapPermit;
  timer: number = -1;
  clock: number = -1;

  constructor(item: Track, id: number, callback: (target: harmonyShare.SharableTarget) => void) {
    this.options = { windowId: id, sendOnly: true };
    this.permit = new TapPermit(item, id, now());
    this.callback = callback;
  }
}

@ObservedV2
export class SongShare {
  readonly panel: boolean = canIUse('SystemCapability.Collaboration.SystemShare');
  readonly knock: boolean = canIUse('SystemCapability.Collaboration.HarmonyShare');
  @Trace opened: boolean = false;
  @Trace item?: Track;
  @Trace busy: boolean = false;
  @Trace remaining: number = 0;
  @Trace waiting: boolean = false;
  @Trace message: string = '';
  cache: string = '';
  private copy?: ShareCopy;
  private settings: Settings;
  private registration?: Registration;
  private generation: number = 0;

  constructor(settings: Settings) {
    this.settings = settings;
  }

  open(item?: Track): void {
    this.close();
    if (!item || !shareSuffix(item)) return;
    this.item = item;
    this.opened = true;
  }

  close(): void {
    ++this.generation;
    this.unregister();
    this.opened = false;
    this.item = undefined;
    this.busy = false;
    this.message = '';
  }

  private unregister(): void {
    this.copy?.discard();
    this.copy = undefined;
    const previous = this.registration;
    this.registration = undefined;
    this.waiting = false;
    if (!previous) return;
    clearTimeout(previous.timer);
    clearInterval(previous.clock);
    try {
      harmonyShare.off('knockShare', previous.options, previous.callback);
    } catch (_) {
      this.settings.log('系统分享监听未正常注销');
    }
  }

  private async check(token: number, item: Track): Promise<boolean> {
    const valid = await unchanged(item);
    if (token !== this.generation || item !== this.item) return false;
    if (valid) return true;
    this.message = '文件或目录已变化，请重新扫描';
    this.settings.log(this.message);
    this.busy = false;
    return false;
  }

  private async prepare(item: Track, token: number): Promise<ShareCopy | undefined> {
    this.busy = true;
    this.message = '';
    if (!await this.check(token, item)) return undefined;
    try {
      const copy = await makeShareCopy(item, this.cache, () => this.generation !== token);
      if (token === this.generation) return copy;
      copy.discard();
    } catch (error) {
      if (token === this.generation) {
        this.busy = false;
        this.message = '无法暂存曲目，请检查文件和内置空间' + errorCode(error as BusinessError);
        this.settings.log(this.message);
      }
    }
    return undefined;
  }

  async showPanel(context: common.UIAbilityContext): Promise<void> {
    const item = this.item;
    if (!item || !this.panel || this.busy || this.waiting) return;
    const token = ++this.generation;
    const copy = await this.prepare(item, token);
    if (!copy) return;
    if (token !== this.generation) {
      copy.discard();
      return;
    }
    try {
      const presenter = new systemShare.ShareController(dataFor(item, copy));
      await presenter.show(context, { anchor: 'shareTrack' });
      copy.submitted();
      if (token === this.generation) this.close();
    } catch (error) {
      copy.discard();
      if (token !== this.generation) return;
      this.busy = false;
      this.message = '无法打开系统分享' + errorCode(error as BusinessError);
      this.settings.log(this.message);
    }
  }

  async listen(): Promise<void> {
    const item = this.item;
    if (!item || this.busy || this.waiting || !this.knock) return;
    const token = ++this.generation;
    const copy = await this.prepare(item, token);
    if (!copy) return;
    if (token !== this.generation) {
      copy.discard();
      return;
    }
    this.copy = copy;
    this.busy = false;
    try {
      const main = Lifecycle.main;
      if (!main || !main.isFocused()) throw new Error('请先激活主窗口');
      const id = main.getWindowProperties().id;
      const session = new Registration(item, id, (target: harmonyShare.SharableTarget) => {
        this.send(target, token);
      });
      harmonyShare.on('knockShare', session.options, session.callback);
      this.registration = session;
      this.message = '';
      this.remaining = TAP_LIFETIME_MS / 1000;
      this.waiting = true;
      const until = now() + TAP_LIFETIME_MS;
      session.clock = setInterval(() => {
        if (session === this.registration) this.remaining = Math.max(0, Math.ceil((until - now()) / 1000));
      }, 1000);
      this.settings.log('碰一碰已登记 · 等待 60 秒');
      session.timer = setTimeout(() => {
        if (this.registration !== session) return;
        ++this.generation;
        this.unregister();
        this.busy = false;
        this.message = '等待已结束，未发送文件';
      }, TAP_LIFETIME_MS);
    } catch (error) {
      this.unregister();
      this.message = '暂时无法使用碰一碰' + errorCode(error as BusinessError);
      this.settings.log(this.message);
    }
  }

  private async reject(target: harmonyShare.SharableTarget): Promise<void> {
    try {
      await target.reject(harmonyShare.SharableErrorCode.NO_CONTENT_ERROR);
    } catch (_) {
      this.settings.log('系统已结束本次碰一碰');
    }
  }

  private async send(target: harmonyShare.SharableTarget, token: number): Promise<void> {
    const session = this.registration;
    const copy = this.copy;
    const item = this.item;
    const main = Lifecycle.main;
    if (!item || !session || !copy || !main || this.busy || !this.waiting || token !== this.generation) {
      await this.reject(target);
      return;
    }
    this.busy = true;
    let submitted = false;
    try {
      if (!main.isFocused() || !touchedCard(target, main)) {
        this.message = '请用手机顶部轻触曲目卡片';
        return;
      }
      const valid = await this.check(token, item);
      if (!valid || this.registration !== session) return;
      if (!main.isFocused() || !session.permit.take(item, main.getWindowProperties().id, now())) {
        this.message = '本次请求已失效，请重新选择';
        return;
      }
      const request = target.share(dataFor(item, copy));
      this.copy = undefined;
      submitted = true;
      this.unregister();
      await request;
      copy.submitted();
      this.settings.log('已提交碰一碰请求 · 请在系统查看接收结果');
      if (token === this.generation) this.close();
    } catch (error) {
      if (submitted) copy.discard();
      if (token === this.generation) {
        this.message = '未能提交碰一碰请求' + errorCode(error as BusinessError);
        this.settings.log(this.message);
      }
    } finally {
      if (token === this.generation) {
        this.unregister();
        this.busy = false;
      }
      if (!submitted) await this.reject(target);
    }
  }
}
