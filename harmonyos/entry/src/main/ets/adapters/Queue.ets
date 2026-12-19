import { fileIo as fs } from '@kit.CoreFileKit';
import { BusinessError } from '@kit.BasicServicesKit';
import nativeAudio, { JobOptions } from 'libworkbench.so';
import { ArchiveItem } from '../core/Organize';
import { CueSheet, CuePart } from '../core/Cue';
import { emptyEdits, Track, transcodeStem } from '../core/Library';
import { errorCode, filePath, openFolder, openTrack, PictureRef, readSidecar, recheckOutput } from './Files';
import { describeDsp, preset } from '../core/Profiles';
import { Interrupted, RecoveryRow } from '../core/Recovery';
import { Settings } from './Settings';
import { LibraryRoot } from '../core/Locations';
import { fromRoot } from './LibraryLocations';

interface NativeError extends Error {
  storageFault?: boolean;
  incompleteCopy?: boolean;
}

let sequence: number = 0;

@ObservedV2
export class Job {
  id: number;
  source: Track;
  mode: string;
  destination: string;
  destinationKey: string;
  compression: number;
  sampleRate: number = 0;
  bitDepth: number = 0;
  edits: string[];
  sheet?: CueSheet;
  part?: CuePart;
  picture?: PictureRef;
  archive?: ArchiveItem;
  @Trace state: string = '等待中';
  @Trace progress: number = 0;
  @Trace message: string = '';
  storageInterrupted: boolean = false;
  sourceInterrupted: boolean = false;

  constructor(source: Track, mode: string, config: Settings, edits: string[], sheet?: CueSheet, part?: CuePart,
    picture?: PictureRef) {
    this.picture = picture;
    this.sheet = sheet;
    this.part = part;
    this.id = ++sequence;
    this.source = source;
    this.mode = mode;
    this.destination = config.output;
    this.destinationKey = config.outputKey;
    this.compression = config.compression;
    if (preset(mode).id === mode) {
      this.sampleRate = config.sampleRate;
      this.bitDepth = config.bitDepth;
    }
    this.edits = edits.slice();
  }

  get title(): string {
    if (this.part) return 'CUE → ' + this.mode.slice(4).toUpperCase();
    if (this.mode === 'tags') return '标签副本';
    if (this.mode === 'archive') return '归档副本';
    if (this.mode === 'lrc') return '导出 LRC';
    const setting = preset(this.mode);
    const spec = this.sampleRate || this.bitDepth ? ' · ' + describeDsp(this.sampleRate, this.bitDepth) : '';
    return this.source.info.format + ' → ' + (setting.capability ? setting.title : this.mode.toUpperCase()) + spec;
  }

  get pending(): boolean {
    return ['等待中', '进行中', '已暂停', '取消中'].includes(this.state);
  }
}

@ObservedV2
export class Queue {
  @Trace jobs: Job[] = [];
  @Trace current?: Job;
  cache: string = '';
  refreshSources?: () => Promise<void>;
  sourceAvailable?: (item: Track) => boolean;
  saved?: (edits: string[], source: Track, picture?: PictureRef) => void;
  private settings: Settings;
  private timer: number = -1;
  private closed: boolean = false;

  constructor(settings: Settings) {
    this.settings = settings;
  }

  enqueue(items: Track[], mode: string, edits: string[] = emptyEdits(), picture?: PictureRef): void {
    if (this.closed || !this.settings.output || !items.length) return;
    const batch = items.map((item: Track) => new Job(item, mode, this.settings, edits, undefined, undefined, picture));
    this.add(batch);
  }

  archive(plan: ArchiveItem[]): void {
    if (this.closed || !this.settings.output || !plan.length) return;
    this.add(plan.map((item: ArchiveItem) => {
      const job = new Job(item.track, 'archive', this.settings, emptyEdits());
      job.archive = item;
      return job;
    }));
  }

  split(sheet: CueSheet, format: string): void {
    if (this.closed || !this.settings.output || !sheet.parts.length) return;
    this.add(sheet.parts.map((part: CuePart) =>
      new Job(sheet.source, 'cue-' + format, this.settings, part.edits, sheet, part)));
  }

  private checkpoint(): void {
    const items: Interrupted[] = [];
    for (const job of this.jobs) {
      if (job.source.temporary || !job.pending || job.state === '取消中' || preset(job.mode).id !== job.mode ||
        job.storageInterrupted || job.sourceInterrupted) continue;
      items.push({ stamp: job.source.info.stamp, libraryKey: job.source.libraryKey, destinationKey: job.destinationKey,
        profile: job.mode, sampleRate: job.sampleRate, bitDepth: job.bitDepth, compression: job.compression });
    }
    this.settings.checkpoint(items);
  }

  discardRecovery(): void {
    this.settings.recovery = [];
    this.checkpoint();
  }

  restart(rows: RecoveryRow[]): void {
    if (this.closed || !this.settings.output || this.current) return;
    const batch: Job[] = [];
    const accepted = new Set<number>();
    for (const row of rows) {
      const item = this.settings.recovery[row.index];
      if (!row.source || !item || item.stamp !== row.source.info.stamp ||
        this.sourceAvailable?.(row.source) === false || accepted.has(row.index)) continue;
      const job = new Job(row.source, item.profile, this.settings, emptyEdits());
      job.compression = item.compression;
      job.sampleRate = item.sampleRate;
      job.bitDepth = item.bitDepth;
      batch.push(job);
      accepted.add(row.index);
    }
    if (!batch.length) return;
    this.settings.recovery = this.settings.recovery.filter((item: Interrupted, i: number) => !accepted.has(i));
    this.add(batch);
  }

  private add(batch: Job[]): void {
    this.jobs = this.jobs.concat(batch);
    this.checkpoint();
    this.settings.log('加入本地队列 · ' + batch.length.toString() + ' 项');
    this.next();
  }

  pause(job: Job): void {
    if (this.current !== job || job.state !== '进行中') return;
    if (nativeAudio.control(job.id, 'pause') >= 0) {
      job.state = '已暂停';
      this.settings.log('已暂停本地任务');
    }
  }

  resume(job: Job): void {
    if (this.current !== job || job.state !== '已暂停') return;
    nativeAudio.control(job.id, 'resume');
    job.state = '进行中';
    this.settings.log('已恢复本地任务');
  }

  cancel(job: Job, save: boolean = true): void {
    if (job.state === '等待中') {
      job.state = '已取消';
    } else if (job === this.current && job.pending) {
      job.state = '取消中';
      nativeAudio.control(job.id, 'cancel');
    }
    if (save) this.checkpoint();
  }

  disconnectSource(root: LibraryRoot): void {
    for (const job of this.jobs) {
      if (!job.pending || !fromRoot(job.source, root)) continue;
      job.sourceInterrupted = true;
      if (job === this.current) {
        nativeAudio.control(job.id, 'cancel');
      } else {
        job.state = '音乐库离线';
        job.message = '请重新连接音乐库后重试';
      }
    }
  }

  retry(job: Job): void {
    if (job.pending || !this.settings.output || this.sourceAvailable?.(job.source) === false) return;
    if (this.closed) return;
    const retry = new Job(job.source, job.mode, this.settings, job.edits, job.sheet, job.part, job.picture);
    retry.compression = job.compression;
    retry.sampleRate = job.sampleRate;
    retry.bitDepth = job.bitDepth;
    retry.archive = job.archive;
    this.add([retry]);
  }

  clearFinished(): void {
    this.jobs = this.jobs.filter((job: Job) => job.pending);
  }

  async cancelAndWait(): Promise<void> {
    this.jobs.forEach((job: Job) => this.cancel(job, false));
    this.checkpoint();
    // Let the native worker finish its rollback before the process exits.
    while (this.current) {
      await new Promise<void>((resolve) => { setTimeout(resolve, 50); });
    }
  }

  close(): void {
    this.closed = true;
    this.jobs.forEach((job: Job) => this.cancel(job, false));
    if (this.timer !== -1) clearInterval(this.timer);
  }

  // Block all remaining writers to the same destination. Keep jobs visible
  // for an explicit re-selection and retry, never auto-resume on reattachment.
  private interruptOutput(uri: string, key: string): void {
    const cfg = this.settings;
    if (cfg.output !== uri || cfg.outputKey !== key) return;
    if (cfg.remembered) cfg.unavailableOutput = uri;
    cfg.remembered = false;
    cfg.verifiedGrant = false;
    cfg.needsPicker = true;
    cfg.output = '';
    for (const job of this.jobs) {
      if (job.destination !== uri || job.destinationKey !== key || !job.pending) continue;
      if (job === this.current) {
        job.storageInterrupted = true;
        nativeAudio.control(job.id, 'cancel');
      } else {
        job.state = '待重新授权';
        job.message = '输出存储状态改变，已停止本次写入';
      }
    }
    cfg.log('输出存储异常 · 等待重新选择目录');
    cfg.save();
  }

  async checkAfterReturn(): Promise<void> {
    const cfg = this.settings;
    const uri = cfg.output;
    const key = cfg.outputKey;
    if (!uri || this.closed) return;
    try {
      await recheckOutput(uri, key, cfg.remembered, cfg.verifiedGrant);
    } catch (_) {
      if (!this.closed) this.interruptOutput(uri, key);
    }
  }

  private async next(): Promise<void> {
    if (this.current || this.closed) return;
    const job = this.jobs.find((item: Job) => item.state === '等待中');
    if (!job) return;
    this.current = job;
    job.state = '进行中';
    const files: fs.File[] = [];
    let checkingOutput = false;
    try {
      if (this.sourceAvailable?.(job.source) === false) {
        job.sourceInterrupted = true;
        throw new Error('音乐库已断开');
      }
      if (job.sheet && (await readSidecar(job.sheet.uri, true)) !== job.sheet.text) {
        throw new Error('分轨表已经变化，请重新载入 CUE');
      }
      files.push(await openTrack(job.source.uri));
      files.push(await openFolder(this.cache));
      checkingOutput = true;
      if (this.settings.output !== job.destination || this.settings.outputKey !== job.destinationKey) {
        throw new Error('输出目录已变化，请重新选择');
      }
      await recheckOutput(job.destination, job.destinationKey, this.settings.remembered, this.settings.verifiedGrant);
      files.push(await openFolder(job.destination));
      if (nativeAudio.directoryKey(files[2].fd) !== job.destinationKey) {
        throw new Error('输出目录已变化，请重新选择');
      }
      checkingOutput = false;
      if (job.picture) files.push(await openTrack(job.picture.uri));
      if (job.sourceInterrupted) throw new Error('音乐库已断开');
      if (job.storageInterrupted) throw new Error('输出存储状态已变化');
      if (this.closed || this.current?.state === '取消中') throw new Error('任务已取消');
      const stem = job.part?.stem ?? transcodeStem(job.edits[0] || job.source.field(0), job.source.name);
      const options: JobOptions = {
        sourcePath: job.source.libraryUri ? filePath(job.source.uri) : '',
        libraryPath: filePath(job.source.libraryUri), libraryKey: job.source.libraryKey,
        stamp: job.source.info.stamp, mode: job.mode, stem: job.archive?.stem ?? stem,
        sampleRate: job.sampleRate, bitDepth: job.bitDepth,
        compression: job.compression, edits: job.edits, firstTick: job.part?.firstTick ?? -1,
        endTick: job.part?.endTick ?? -1, picture: job.picture ? files[3].fd : -1,
        delivery: false, pictureStamp: job.picture?.stamp ?? '', artistFolder: job.archive?.artist ?? '',
        albumFolder: job.archive?.album ?? '', destinationPath: filePath(job.destination)
      };
      const result = nativeAudio.run(files[0].fd, files[1].fd, files[2].fd, job.id, options);
      this.timer = setInterval(() => {
        const progress = nativeAudio.control(job.id, 'progress');
        if (progress >= 0) job.progress = progress;
      }, 120);
      job.message = await result;
      job.progress = 100;
      job.state = '已完成';
      if (job.mode === 'tags' && !this.closed) this.saved?.(job.edits, job.source, job.picture);
      this.settings.log(job.title + ' · 已完成');
    } catch (error) {
      // A source error can arrive before the periodic directory check. Keep a
      // separate, healthy output grant when the music library goes offline.
      if (!this.closed && !job.sourceInterrupted && job.source.libraryUri) await this.refreshSources?.();
      if ((error as NativeError).incompleteCopy) {
        // Cancellation is not a successful rollback if the provider refused cleanup.
        this.interruptOutput(job.destination, job.destinationKey);
        job.state = '请检查副本';
        job.message = (error as NativeError).message;
      } else if (this.closed || this.current?.state === '取消中') {
        job.state = '已取消';
        job.message = '原件保留';
      } else if (job.sourceInterrupted) {
        job.state = '音乐库离线';
        job.message = '请重新连接音乐库后重试';
      } else {
        const cause = error as BusinessError;
        if (checkingOutput || (error as NativeError).storageFault || job.storageInterrupted) {
          this.interruptOutput(job.destination, job.destinationKey);
          job.state = '待重新授权';
        } else if (cause.message === '音乐库已断开或发生变化，请重新连接') {
          job.state = '音乐库离线';
        } else {
          job.state = '失败';
        }
        // Native errors are fixed messages. System errors may contain a path, so expose only the code.
        job.message = cause.code ? '文件访问失败，请检查目录授权' + errorCode(cause) : (cause.message || '任务未完成');
        if (job.storageInterrupted && job.message === '任务已取消') job.message = '存储已断开或授权已失效';
      }
      this.settings.log(job.title + ' · ' + job.state);
    } finally {
      if (this.timer !== -1) clearInterval(this.timer);
      this.timer = -1;
      for (const file of files) await fs.close(file).catch(() => {});
      this.current = undefined;
      if (!this.closed) this.checkpoint();
      this.next();
    }
  }
}
