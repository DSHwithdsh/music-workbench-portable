import { fileIo as fs } from '@kit.CoreFileKit';
import { BusinessError } from '@kit.BasicServicesKit';
import nativeAudio, { JobOptions } from 'libworkbench.so';
import { ArchiveItem } from '../core/Organize';
import { CueSheet, CuePart } from '../core/Cue';
import { emptyEdits, Track, transcodeStem } from '../core/Library';
import { errorCode, openFolder, openTrack, PictureRef, readSidecar } from './Files';
import { describeDsp, preset } from '../core/Profiles';
import { Settings } from './Settings';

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

  private add(batch: Job[]): void {
    this.jobs = this.jobs.concat(batch);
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

  cancel(job: Job): void {
    if (job.state === '等待中') {
      job.state = '已取消';
    } else if (job === this.current && job.pending) {
      job.state = '取消中';
      nativeAudio.control(job.id, 'cancel');
    }
  }

  retry(job: Job): void {
    if (job.pending || !this.settings.output) return;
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
    this.jobs.forEach((job: Job) => this.cancel(job));
    // Let the native worker finish its rollback before the process exits.
    while (this.current) {
      await new Promise<void>((resolve) => { setTimeout(resolve, 50); });
    }
  }

  close(): void {
    this.closed = true;
    this.jobs.forEach((job: Job) => this.cancel(job));
    if (this.timer !== -1) clearInterval(this.timer);
  }

  private async next(): Promise<void> {
    if (this.current || this.closed) return;
    const job = this.jobs.find((item: Job) => item.state === '等待中');
    if (!job) return;
    this.current = job;
    job.state = '进行中';
    const files: fs.File[] = [];
    try {
      if (job.sheet && (await readSidecar(job.sheet.uri, true)) !== job.sheet.text) {
        throw new Error('分轨表已经变化，请重新载入 CUE');
      }
      files.push(await openTrack(job.source.uri));
      files.push(await openFolder(this.cache));
      files.push(await openFolder(job.destination));
      if (nativeAudio.directoryKey(files[2].fd) !== job.destinationKey) {
        throw new Error('输出目录已变化，请重新选择');
      }
      if (job.picture) files.push(await openTrack(job.picture.uri));
      if (this.closed || this.current?.state === '取消中') throw new Error('任务已取消');
      const stem = job.part?.stem ?? transcodeStem(job.edits[0] || job.source.field(0), job.source.name);
      const options: JobOptions = {
        stamp: job.source.info.stamp, mode: job.mode, stem: job.archive?.stem ?? stem,
        sampleRate: job.sampleRate, bitDepth: job.bitDepth,
        compression: job.compression, edits: job.edits, firstTick: job.part?.firstTick ?? -1,
        endTick: job.part?.endTick ?? -1, picture: job.picture ? files[3].fd : -1,
        pictureStamp: job.picture?.stamp ?? '', artistFolder: job.archive?.artist ?? '',
        albumFolder: job.archive?.album ?? ''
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
      if (this.closed || this.current?.state === '取消中') {
        job.state = '已取消';
        job.message = '原件保留';
      } else {
        const cause = error as BusinessError;
        job.state = '失败';
        // Native errors are fixed messages. System errors may contain a path, so expose only the code.
        job.message = cause.code ? '文件访问失败，请检查目录授权' + errorCode(cause) : (cause.message || '任务未完成');
      }
      this.settings.log(job.title + ' · ' + job.state);
    } finally {
      if (this.timer !== -1) clearInterval(this.timer);
      this.timer = -1;
      for (const file of files) await fs.close(file).catch(() => {});
      this.current = undefined;
      this.next();
    }
  }
}
