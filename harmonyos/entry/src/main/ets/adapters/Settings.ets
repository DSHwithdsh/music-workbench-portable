import { common, ConfigurationConstant } from '@kit.AbilityKit';
import { preferences } from '@kit.ArkData';
import { hilog } from '@kit.PerformanceAnalysisKit';
import { preset } from '../core/Profiles';
import { two } from '../core/Library';

export const VERSION: string = '0.1.0';
export const THEMES: string[] = ['跟随系统', '浅色', '深色'];

@ObservedV2
export class Settings {
  @Trace theme: number = 0;
  @Trace volume: number = 40;
  @Trace output: string = '';
  @Trace unavailableOutput: string = '';
  outputKey: string = '';
  @Trace remembered: boolean = false;
  @Trace verifiedGrant: boolean = false;
  @Trace compression: number = 5;
  @Trace profile: string = 'flac';
  @Trace entries: string[] = [];
  @Trace statistics: boolean = true;
  @Trace showNotes: boolean = false;
  @Trace writeFailed: boolean = false;
  private store?: preferences.Preferences;
  private context?: common.UIAbilityContext;
  private timer: number = -1;

  open(context: common.UIAbilityContext): void {
    this.context = context;
    try {
      const p = preferences.getPreferencesSync(context, { name: 'music_workbench_pc' });
      this.store = p;
      this.volume = this.number('volume', 40, 0, 100);
      this.compression = this.number('flac_compression', 5, 0, 8);
      this.theme = this.number('theme', 0, 0, THEMES.length - 1);
      const profile = p.getSync('active_transcode_preset', 'flac');
      this.profile = typeof profile === 'string' ? preset(profile).id : 'flac';
      const output = p.getSync('transcode_output', '');
      this.unavailableOutput = typeof output === 'string' && output.startsWith('file://') ? output : '';
      const directoryId = p.getSync('harmonyos_output_identity', '');
      this.outputKey = typeof directoryId === 'string' ? directoryId : '';
      this.statistics = p.getSync('local_statistics', true) === true;
      this.showNotes = p.getSync('harmonyos_last_seen', '') !== VERSION;
      const log = p.getSync('recent_events', '');
      if (typeof log === 'string' && log.length) this.entries = log.split('\n').slice(0, 80);
      this.applyTheme(this.theme);
    } catch (_) {
      this.writeFailed = true;
    }
  }

  private number(key: string, fallback: number, min: number, max: number): number {
    try {
      const value = this.store?.getSync(key, fallback);
      return typeof value === 'number' && Number.isFinite(value) &&
        value >= min && value <= max ? Math.round(value) : fallback;
    } catch (_) {
      this.writeFailed = true;
      return fallback;
    }
  }

  applyTheme(index: number): void {
    try {
      this.context?.getApplicationContext().setColorMode(index === 0 ? ConfigurationConstant.ColorMode.COLOR_MODE_NOT_SET :
        (index === 1 ? ConfigurationConstant.ColorMode.COLOR_MODE_LIGHT : ConfigurationConstant.ColorMode.COLOR_MODE_DARK));
      this.theme = index;
    } catch (_) {
      this.log('当前系统未能切换外观');
    }
  }

  log(message: string): void {
    // Only fixed application events and counts are passed here, never a URI, title, token or raw exception.
    const now = new Date();
    const time = two(now.getHours()) + ':' + two(now.getMinutes()) + ':' + two(now.getSeconds());
    this.entries = [time + '  ' + message].concat(this.entries).slice(0, 80);
    hilog.info(0x0000, 'MusicWorkbench', '%{public}s', message);
    this.saveSoon();
  }

  saveSoon(): void {
    if (this.timer !== -1) clearTimeout(this.timer);
    this.timer = setTimeout(() => { this.save(); }, 250);
  }

  save(finalWrite: boolean = false): void {
    if (this.timer !== -1) clearTimeout(this.timer);
    this.timer = -1;
    const p = this.store;
    if (!p) return;
    try {
      p.putSync('theme', this.theme);
      p.putSync('local_statistics', this.statistics);
      p.putSync('volume', Math.round(this.volume));
      p.putSync('flac_compression', this.compression);
      p.putSync('active_transcode_preset', this.profile);
      p.putSync('transcode_output', this.remembered ? this.output : this.unavailableOutput);
      p.putSync('harmonyos_output_identity', this.remembered || this.unavailableOutput ? this.outputKey : '');
      p.putSync('recent_events', this.entries.join('\n'));
      if (!this.showNotes) p.putSync('harmonyos_last_seen', VERSION);
      if (finalWrite) {
        p.flushSync();
        return;
      }
      p.flush().then(() => { this.writeFailed = false; }).catch(() => { this.writeFailed = true; });
    } catch (_) {
      this.writeFailed = true;
    }
  }
}
