import { BusinessError, systemDateTime } from '@kit.BasicServicesKit';
import { uniformTypeDescriptor } from '@kit.ArkData';
import { harmonyShare, systemShare } from '@kit.ShareKit';
import { Track } from '../core/Library';
import { TAP_LIFETIME_MS } from '../core/Sharing';
import { errorCode } from './Files';
import { Lifecycle } from './Lifecycle';
import { Settings } from './Settings';
import { InboxSlot } from './TransferStore';

class InboxRequest {
  readonly slot: InboxSlot;
  readonly options: harmonyShare.RecvCapabilityRegistry;
  readonly callback: (target: harmonyShare.ReceivableTarget) => void;
  readonly end: number;
  registered: boolean = false;
  processing: boolean = false;
  timer: number = -1;

  constructor(slot: InboxSlot, id: number, callback: (target: harmonyShare.ReceivableTarget) => void) {
    this.slot = slot;
    this.options = { windowId: id,
      capabilities: [{ utd: uniformTypeDescriptor.UniformDataType.AUDIO, maxSupportedCount: 1 }] };
    this.callback = callback;
    this.end = systemDateTime.getUptime(systemDateTime.TimeType.STARTUP) + TAP_LIFETIME_MS;
  }
}

@ObservedV2
export class SongInbox {
  @Trace opened: boolean = false;
  @Trace busy: boolean = false;
  @Trace remaining: number = 0;
  @Trace message: string = '';
  @Trace ready?: Track;
  @Trace available: boolean = false;
  cache: string = '';
  private active?: InboxRequest;
  private generation: number = 0;
  private kept: InboxSlot[] = [];
  private settings: Settings;

  constructor(settings: Settings) {
    this.settings = settings;
  }

  open(): void {
    if (!this.available) return;
    this.close();
    this.opened = true;
  }

  private stopListening(request: InboxRequest): void {
    clearInterval(request.timer);
    this.remaining = 0;
    if (!request.registered) return;
    request.registered = false;
    try {
      harmonyShare.off('dataReceive', request.options, request.callback);
    } catch (_) {
      this.settings.log('接收监听未正常注销');
    }
  }

  private reset(message: string = ''): void {
    ++this.generation;
    const request = this.active;
    this.active = undefined;
    if (request) {
      this.stopListening(request);
      request.slot.discard();
    }
    this.ready = undefined;
    this.busy = false;
    this.message = message;
    if (message) this.settings.log(message);
  }

  close(): void {
    this.reset();
    this.opened = false;
  }

  dispose(): void {
    this.close();
    this.kept.forEach((slot: InboxSlot) => slot.discard());
    this.kept = [];
  }

  take(): Track | undefined {
    if (!this.ready || !this.active || !this.opened) return undefined;
    const track = this.ready;
    this.kept.push(this.active.slot);
    this.active = undefined;
    this.close();
    return track;
  }

  async listen(): Promise<void> {
    if (!this.available || !this.opened || this.busy || this.active) return;
    const token = ++this.generation;
    this.busy = true;
    this.message = '';
    let slot: InboxSlot | undefined = undefined;
    try {
      slot = await InboxSlot.create(this.cache);
      if (token !== this.generation) {
        slot.discard();
        return;
      }
      const main = Lifecycle.main;
      if (!main || !main.isFocused()) {
        slot.discard();
        this.reset('请先激活工作台窗口');
        return;
      }
      const request: InboxRequest = new InboxRequest(slot, main.getWindowProperties().id,
        (target: harmonyShare.ReceivableTarget) => { this.receive(target, token); });
      this.active = request;
      harmonyShare.on('dataReceive', request.options, request.callback);
      request.registered = true;
      this.remaining = TAP_LIFETIME_MS / 1000;
      this.busy = false;
      this.settings.log('碰一碰接收已登记 · 等待 60 秒');
      request.timer = setInterval(() => {
        if (this.active !== request || !request.registered) return;
        const ms = request.end - systemDateTime.getUptime(systemDateTime.TimeType.STARTUP);
        if (ms <= 0) this.reset('等待已结束，未接收文件');
        else this.remaining = Math.ceil(ms / 1000);
      }, 1000);
    } catch (error) {
      if (slot && this.active?.slot !== slot) slot.discard();
      if (token === this.generation) this.reset('暂时无法接收，请检查系统与存储空间' + errorCode(error as BusinessError));
    }
  }

  private async receive(target: harmonyShare.ReceivableTarget, token: number): Promise<void> {
    const main = Lifecycle.main;
    const request = this.active;
    let accepted = false;
    try {
      if (token !== this.generation || !request || !request.registered || this.busy || !this.opened || !main ||
        main.getWindowProperties().id !== request.options.windowId || !main.isFocused() ||
        systemDateTime.getUptime(systemDateTime.TimeType.STARTUP) >= request.end) return;
      this.busy = true;
      // Keep the system registration alive while it is writing. The busy
      // state rejects a second sender and the original wait timer ends here.
      clearInterval(request.timer);
      this.remaining = 0;
      await target.receive(request.slot.uri, {
        onDataReceived: (data: systemShare.SharedData) => { this.inspect(data, request); },
        onResult: (code: harmonyShare.ShareResultCode) => {
          if (this.active === request && code !== harmonyShare.ShareResultCode.SHARE_SUCCESS) {
            this.reset('手机传输已取消或未完成');
          }
        }
      });
      accepted = true;
    } catch (error) {
      if (token === this.generation) this.reset('手机传输未能开始' + errorCode(error as BusinessError));
    } finally {
      if (!accepted) {
        try {
          // The 6.0.0.48 PC image implements reject() but omits the runtime enum object.
          // Use the documented numeric value (NO_RECEIVABLE_ERROR) on that system as well.
          const unavailable: harmonyShare.ReceivableErrorCode = 1;
          await target.reject(unavailable);
        } catch (_) {
          this.settings.log('系统已结束接收请求');
        }
      }
    }
  }

  private async inspect(data: systemShare.SharedData, request: InboxRequest): Promise<void> {
    if (this.active !== request || !this.busy || request.processing) return;
    request.processing = true;
    this.stopListening(request);
    try {
      const records = data.getRecords();
      if (records.length !== 1 || !records[0].uri) throw new Error('未收到单个文件');
      const song = await request.slot.verify(records[0].uri);
      if (this.active !== request) return;
      this.ready = song;
      this.busy = false;
    } catch (_) {
      if (this.active === request) this.reset('请传入一首有效的 WAV、FLAC、M4A 或 MP3');
    }
  }
}
