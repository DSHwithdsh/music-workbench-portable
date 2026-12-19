import { decodeProofs, DownloadProof, encodeProofs, storedLayout } from '../core/DownloadPlan';
import { STORES } from '../core/Catalog';
import { Immersive } from './Immersive';
import { common, ConfigurationConstant } from '@kit.AbilityKit';
import { preferences } from '@kit.ArkData';
import { hilog } from '@kit.PerformanceAnalysisKit';
import { DEPTHS, optionValue, preset, RATES, readOption, restorePresets, SavedPreset } from '../core/Profiles';
import { Interrupted, restoreJournal } from '../core/Recovery';
import { harmonyVersion, two } from '../core/Library';
import { LibraryRoot, savedLibrary } from '../core/Locations';

export const VERSION: string = '0.1.0';
export const THEMES: string[] = ['跟随系统', '浅色', '深色'];

@ObservedV2
export class Settings {
  readonly materials: Immersive = new Immersive();
  @Trace lightSense: boolean = true;
  @Trace theme: number = 0;
  @Trace volume: number = 40;
  @Trace library?: LibraryRoot;
  @Trace output: string = '';
  @Trace unavailableOutput: string = '';
  outputKey: string = '';
  @Trace remembered: boolean = false;
  @Trace verifiedGrant: boolean = false;
  @Trace needsPicker: boolean = false;
  @Trace compression: number = 5;
  @Trace profile: string = 'flac';
  @Trace sampleRate: number = 0;
  @Trace bitDepth: number = 0;
  @Trace custom: SavedPreset[] = [];
  @Trace entries: string[] = [];
  @Trace statistics: boolean = true;
  @Trace showNotes: boolean = false;
  @Trace autoUpdateReminder: boolean = false;
  @Trace skippedRelease: string = '';
  @Trace storefront: string = 'us';
  @Trace skipExisting: boolean = true;
  @Trace folderLayout: string = 'artist_album';
  @Trace fillAfterDownload: boolean = false;
  @Trace guideSeen: boolean = true;
  @Trace writeFailed: boolean = false;
  @Trace recovery: Interrupted[] = [];
  @Trace journalFailed: boolean = false;
  proofs: DownloadProof[] = [];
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
      const journal = p.getSync('pending_transcodes_v1', '');
      if (typeof journal === 'string' && journal) this.recovery = restoreJournal(journal);
      this.lightSense = p.getSync('harmonyos_immersive', true) === true;
      this.theme = this.number('theme', 0, 0, THEMES.length - 1);
      const profile = p.getSync('active_transcode_preset', 'flac');
      this.profile = typeof profile === 'string' ? preset(profile).id : 'flac';
      this.sampleRate = readOption(p.getSync('dsp_sample_rate', 'original'), RATES);
      this.bitDepth = readOption(p.getSync('dsp_bit_depth', 'original'), DEPTHS);
      const custom = p.getSync('harmonyos_presets', '');
      if (typeof custom === 'string') this.custom = restorePresets(custom);
      const source = p.getSync('harmonyos_default_library', '');
      if (typeof source === 'string') this.library = savedLibrary(source);
      const output = p.getSync('transcode_output', '');
      this.unavailableOutput = typeof output === 'string' && output.startsWith('file://') ? output : '';
      const directoryId = p.getSync('harmonyos_output_identity', '');
      this.outputKey = typeof directoryId === 'string' ? directoryId : '';
      this.needsPicker = p.getSync('harmonyos_output_needs_picker', false) === true;
      this.statistics = p.getSync('local_statistics', true) === true;
      this.showNotes = p.getSync('harmonyos_last_seen', '') !== VERSION;
      this.autoUpdateReminder = p.getSync('harmonyos_update_reminder', false) === true;
      const skipped = p.getSync('harmonyos_skipped_release', '');
      if (typeof skipped === 'string' && skipped.length <= 64 && harmonyVersion(skipped)) this.skippedRelease = skipped;
      const store = p.getSync('storefront', 'us');
      if (typeof store === 'string' && STORES.includes(store)) this.storefront = store;
      const priorDownloads = p.hasSync('skip_existing_downloads');
      this.skipExisting = p.getSync('skip_existing_downloads', true) === true;
      const layout = p.getSync('folder_layout', '');
      this.folderLayout = storedLayout(typeof layout === 'string' ? layout : '', priorDownloads);
      this.fillAfterDownload = p.getSync('auto_tag_after_download', priorDownloads) === true;
      // Upgrades from builds that predate this guide must not block existing libraries or recovery.
      this.guideSeen = p.getSync('harmonyos_guide_seen', p.hasSync('theme') || p.hasSync('harmonyos_last_seen')) !== false;
      const proofs = p.getSync('download_receipts_v1', '');
      if (typeof proofs === 'string') this.proofs = decodeProofs(proofs);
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

  // A checkpoint precedes starting the next native job. Only a full track
  // can be restarted, never append to a potentially incomplete output.
  checkpoint(items: Interrupted[]): void {
    if (!this.store) {
      this.journalFailed = true;
      return;
    }
    try {
      const rows = this.recovery.concat(items);
      const text = rows.length ? JSON.stringify(rows) : '';
      if (text.length > 8 * 1024 * 1024) throw new Error('队列记录过大');
      this.store.putSync('pending_transcodes_v1', text);
      this.store.flushSync();
      this.journalFailed = false;
    } catch (_) {
      this.journalFailed = true;
    }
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
      p.putSync('harmonyos_immersive', this.lightSense);
      p.putSync('download_receipts_v1', encodeProofs(this.proofs));
      p.putSync('storefront', this.storefront);
      p.putSync('skip_existing_downloads', this.skipExisting);
      p.putSync('folder_layout', this.folderLayout);
      p.putSync('auto_tag_after_download', this.fillAfterDownload);
      p.putSync('harmonyos_guide_seen', this.guideSeen);
      p.putSync('theme', this.theme);
      p.putSync('local_statistics', this.statistics);
      p.putSync('harmonyos_output_needs_picker', this.needsPicker);
      p.putSync('volume', Math.round(this.volume));
      p.putSync('flac_compression', this.compression);
      p.putSync('active_transcode_preset', this.profile);
      p.putSync('dsp_sample_rate', optionValue(this.sampleRate));
      p.putSync('dsp_bit_depth', optionValue(this.bitDepth));
      p.putSync('harmonyos_presets', JSON.stringify(this.custom));
      p.putSync('harmonyos_default_library', this.library ? JSON.stringify(this.library) : '');
      p.putSync('transcode_output', this.remembered ? this.output : this.unavailableOutput);
      p.putSync('harmonyos_output_identity', this.remembered || this.unavailableOutput ? this.outputKey : '');
      p.putSync('recent_events', this.entries.join('\n'));
      p.putSync('harmonyos_update_reminder', this.autoUpdateReminder);
      p.putSync('harmonyos_skipped_release', this.skippedRelease);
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
