import { util } from '@kit.ArkTS';
import { deviceInfo } from '@kit.BasicServicesKit';
import { http } from '@kit.NetworkKit';
import { HarmonyReleases, releaseList } from '../core/Releases';
import { VERSION, Settings } from './Settings';

@ObservedV2
export class ReleaseCheck {
  @Trace busy: boolean = false;
  @Trace failed: boolean = false;
  @Trace tag: string = '';
  @Trace summary: string = '';
  @Trace banner: boolean = false;
  private sequence: number = 0;
  private request?: http.HttpRequest;
  private settings: Settings;
  private automatic: boolean = false;

  constructor(settings: Settings) {
    this.settings = settings;
  }

  private async page(index: number): Promise<string> {
    const req = http.createHttp();
    this.request = req;
    const options: http.HttpRequestOptions = {
      method: http.RequestMethod.GET, usingCache: false, connectTimeout: 5000, readTimeout: 9000,
      expectDataType: http.HttpDataType.ARRAY_BUFFER, maxLimit: 2 * 1024 * 1024,
      header: { 'Accept': 'application/vnd.github+json', 'User-Agent': 'MusicWorkbench-HarmonyOS',
        'X-GitHub-Api-Version': '2026-03-10' }
    };
    if (deviceInfo.sdkApiVersion >= 23) options.maxRedirects = 0;
    try {
      const result = await req.request(releaseList(index), options);
      if (result.responseCode === 403 || result.responseCode === 429) throw new Error('limited');
      if (result.responseCode !== 200 || !(result.result instanceof ArrayBuffer)) throw new Error('unavailable');
      return util.TextDecoder.create('utf-8').decodeToString(new Uint8Array(result.result as ArrayBuffer));
    } catch (error) {
      if ((error as Error).message === 'limited') throw error as Error;
      throw new Error('unavailable');
    } finally {
      if (this.request === req) {
        this.request = undefined;
        req.destroy();
      }
    }
  }

  async check(automatic: boolean = false): Promise<void> {
    if (this.busy || (automatic && !this.settings.autoUpdateReminder)) return;
    const sequence = ++this.sequence;
    this.busy = true;
    this.automatic = automatic;
    this.failed = false;
    this.tag = '';
    this.summary = '';
    this.banner = false;
    const releases = new HarmonyReleases();
    let index = 1;
    try {
      for (;;) {
        const body = await this.page(index);
        if (this.sequence !== sequence) return;
        if (!releases.add(body)) break;
        // A repeated or malformed full page must not exhaust the public API.
        if (++index > 10) throw new Error('incomplete');
      }
      this.summary = releases.summary(VERSION);
      if (releases.notice(VERSION, this.settings.skippedRelease, automatic)) {
        this.tag = releases.tag;
        this.banner = automatic;
      }
    } catch (error) {
      if (this.sequence !== sequence) return;
      this.failed = true;
      const reason = (error as Error).message;
      this.summary = reason === 'limited' ? 'GitHub 暂时限制访问，请稍后再试' :
        reason === 'incomplete' ? '未能读完版本列表，请稍后重试' : '无法读取鸿蒙版本列表，请检查网络后重试';
    } finally {
      if (sequence === this.sequence) this.busy = false;
    }
  }

  remind(value: boolean): void {
    this.settings.autoUpdateReminder = value;
    this.settings.save();
    if (!value && this.automatic) this.cancel();
    if (!value) this.banner = false;
  }

  skip(): void {
    if (!this.tag) return;
    this.settings.skippedRelease = this.tag;
    this.settings.save();
    this.banner = false;
  }

  cancel(): void {
    this.sequence++;
    this.request?.destroy();
    this.request = undefined;
    this.busy = false;
  }
}
