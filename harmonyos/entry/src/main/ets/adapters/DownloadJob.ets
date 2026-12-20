import { util } from '@kit.ArkTS';
import { BusinessError } from '@kit.BasicServicesKit';
import nativeAudio from 'libworkbench.so';
import { ServiceItem } from '../core/Catalog';
import { ExportPlan, plans } from '../core/DownloadPlan';
import { fileSize } from '../core/Library';
import { preset } from '../core/Profiles';
import { DownloadSource, RemoteTask } from './AMDLClient';
import { DownloadFile, OutputIndex, Product, delay } from './DownloadFile';
import { Settings } from './Settings';

interface NativeError extends Error {
  storageFault?: boolean;
  incompleteCopy?: boolean;
}

let sequence: number = 1000000000;

@ObservedV2
export class DownloadJob {
  readonly id: number = ++sequence;
  readonly file: ServiceItem;
  readonly output: DownloadFile;
  readonly outputs: ExportPlan[];
  readonly skip: boolean;
  readonly client: DownloadSource;
  private key: string = util.generateRandomUUID();
  private expected: string = '';
  private retiring: boolean = false;
  private task?: RemoteTask;
  private stop: boolean = false;
  private hold: boolean = false;
  private native: boolean = false;
  private received: boolean = false;
  private needsAck: boolean = false;
  private disposed: boolean = false;
  private readonly config: Settings;
  @Trace state: string = '等待中';
  @Trace message: string = '';
  @Trace progress: number = 0;
  @Trace bytes: number = 0;
  @Trace products: Product[] = [];
  @Trace removable: boolean = false;
  @Trace canRetry: boolean = false;
  @Trace clean: boolean = true;

  constructor(client: DownloadSource, item: ServiceItem, modes: string[], config: Settings, index: OutputIndex,
    expectedMs: number) {
    this.file = item;
    this.client = client;
    this.output = new DownloadFile(config, item, index, expectedMs);
    this.outputs = plans(item, modes);
    this.config = config;
    this.skip = config.skipExisting;
  }

  get title(): string {
    return this.outputs.map((p: ExportPlan) => p.mode === 'receive' ? this.file.format : preset(p.id).title).join(' + ');
  }

  get pending(): boolean {
    return !this.removable && !this.canRetry;
  }

  get remaining(): boolean {
    return this.canRetry || this.pending;
  }

  get pausable(): boolean {
    return this.state === '下载中' || this.state === '正在转码' || this.state === '正在保存';
  }

  pause(): void {
    if (!this.pausable) return;
    if (this.native && nativeAudio.control(this.id, 'pause') < 0) return;
    this.hold = true;
    this.state = this.native ? '已暂停' : '暂停中';
  }

  resume(): void {
    if (!this.hold || this.stop) return;
    this.hold = false;
    if (this.native) {
      nativeAudio.control(this.id, 'resume');
      this.state = '正在转码';
    } else {
      this.state = '正在继续';
    }
  }

  cancel(): void {
    this.stop = true;
    this.hold = false;
    if (this.native) nativeAudio.control(this.id, 'cancel');
    this.state = '取消中';
  }

  reset(): void {
    if (!this.canRetry || !this.client.active) return;
    this.canRetry = false;
    this.stop = false;
    this.hold = false;
    this.state = '等待中';
    this.message = '';
  }

  private check(): void {
    if (this.stop) throw new Error('已取消');
  }

  private async command(action: string): Promise<RemoteTask> {
    if (!this.task) throw new Error('尚未建立任务');
    const next = await this.client.command(this.file, this.task, action);
    this.task = next;
    return next;
  }

  private async prepare(): Promise<RemoteTask> {
    this.check();
    this.state = '正在准备';
    this.task = this.task ? await this.command('progress') : await this.client.create(this.file, this.key);
    this.check();
    // A cancellation reply may have been lost. Start a fresh remote
    // transfer only if the old buffer has actually been discarded.
    if (this.retiring && this.task.state === 'canceled') {
      this.newRequest();
      this.task = await this.client.create(this.file, this.key);
      this.check();
    }
    this.retiring = false;
    if (this.task.state === 'failed') this.task = await this.command('retry');
    while (this.task.state === 'preparing') {
      this.message = '正在检查来源 · ' + fileSize(this.task.prepared);
      await delay(250);
      this.check();
      this.task = await this.command('progress');
    }
    if (this.task.state === 'paused') this.task = await this.command('resume');
    if (this.task.state !== 'ready' && !(this.needsAck && this.task.state === 'completed')) {
      if (this.task.problem === 'source_changed') throw new Error('源文件已变化，请重新检索');
      throw new Error('来源暂时无法提供文件，请重试');
    }
    if (this.expected && this.task.sha256 !== this.expected) throw new Error('源文件已变化，请重新检索');
    this.expected = this.task.sha256;
    return this.task;
  }

  private newRequest(): void {
    this.key = util.generateRandomUUID();
    this.task = undefined;
    this.received = false;
    this.retiring = false;
  }

  private async retire(): Promise<void> {
    if (!this.task || !this.client.active || this.needsAck || this.output.offset) return;
    if (this.task.state === 'failed') return;
    this.retiring = true;
    try {
      if ((await this.command('cancel')).state === 'canceled') this.newRequest();
    } catch (_) {
      // Resolve the previous task on retry if the reply did not arrive.
    }
  }

  private async waitIfPaused(): Promise<void> {
    this.check();
    if (!this.hold) return;
    await this.output.flush();
    const pause = await this.command('pause');
    if (pause.state !== 'paused') throw new Error('暂停未确认，请重试');
    this.state = '已暂停';
    while (this.hold && !this.stop) await delay(90);
    this.check();
    await this.output.checkOutput();
    if ((await this.command('resume')).state !== 'ready') throw new Error('暂时无法继续下载');
    this.state = '下载中';
  }

  private async transfer(task: RemoteTask): Promise<void> {
    this.check();
    this.state = '下载中';
    await this.output.open(task.task_id, this.file.bytes, this.configCache, () => this.check());
    this.check();
    this.bytes = this.output.offset;
    this.message = '';
    while (this.output.offset < this.file.bytes) {
      await this.waitIfPaused();
      const part = await this.client.block(task, this.output.offset);
      this.check();
      await this.output.write(part);
      this.bytes = this.output.offset;
      this.progress = Math.floor(this.bytes * 70 / this.file.bytes);
    }
    await this.waitIfPaused();
    this.state = '正在校验';
    await this.output.verify(this.file, task.sha256, () => this.check());
    this.received = true;
    this.progress = 72;
  }

  private async finish(plan: ExportPlan, task: RemoteTask): Promise<void> {
    this.check();
    this.native = true;
    this.state = plan.mode === 'receive' ? '正在保存' : '正在转码';
    this.message = plan.mode === 'receive' ? '保留原文件' : preset(plan.mode).title;
    const timer = setInterval(() => {
      const part = nativeAudio.control(this.id, 'progress');
      if (part >= 0) this.progress = Math.floor(72 + 26 * (this.products.length + part / 100) / this.outputs.length);
    }, 150);
    try {
      const product = await this.output.publish(plan, task.sha256, this.id, this.configCache, () => this.check());
      this.products = this.products.concat([product]);
    } finally {
      clearInterval(timer);
      this.native = false;
    }
  }

  private configCache: string = '';

  private async confirm(): Promise<void> {
    this.state = '确认结果';
    for (const product of this.products) {
      if (!await product.unchanged(this.needsAck ? () => this.check() : undefined)) throw new Error('已保存的文件发生变化，请检查输出目录');
    }
    this.check();
    this.needsAck = true;
    if ((await this.command('verify')).state !== 'completed') throw new Error('正在等待来源确认');
    this.progress = 100;
    this.state = '已完成';
    this.message = '';
    this.removable = true;
    this.needsAck = false;
  }

  async execute(cache: string): Promise<void> {
    this.configCache = cache;
    let checking = true;
    try {
      this.check();
      await this.output.checkOutput();
      checking = false;
      const task = await this.prepare();
      this.check();
      this.message = '';
      if (this.needsAck) {
        await this.confirm();
        return;
      }
      this.state = '正在查重';
      const needed: ExportPlan[] = [];
      for (const plan of this.outputs) {
        this.check();
        const prior = this.products.find((item: Product) => item.plan.mode === plan.mode);
        if (prior) {
          if (!await prior.unchanged(() => this.check())) throw new Error('已完成的文件发生变化，请检查输出目录');
          continue;
        }
        const match = this.skip ? await this.output.duplicate(plan, task.sha256, () => this.check()) : undefined;
        if (match) this.products = this.products.concat([match]);
        else needed.push(plan);
      }
      this.check();
      if (!needed.length && !this.received) {
        this.state = '已跳过';
        this.message = '已有相同文件，内容校验一致';
        this.removable = true;
        this.progress = 100;
        await this.command('cancel').catch(() => {});
        return;
      }
      if (needed.length) {
        await this.transfer(task);
        for (const plan of needed) {
          this.check();
          await this.finish(plan, task);
        }
      }
      this.check();
      await this.confirm();
    } catch (error) {
      const problem = error as NativeError;
      const unsafe = this.output.published || problem.incompleteCopy;
      if (unsafe) {
        this.state = '请检查文件';
        this.message = '请检查输出目录' + (this.output.published ? ' · ' + this.output.published : '');
        this.removable = true;
      } else if (this.stop) {
        this.state = '已取消';
        this.message = this.products.length ? '已保存的文件保留' : '';
        this.removable = true;
      } else {
        this.state = this.needsAck ? '待确认' : '失败';
        this.message = this.needsAck ?
          (problem.message.startsWith('已保存的文件发生变化') ? problem.message : '文件已保存，重试只核对结果') :
          (error as BusinessError).code ? '文件访问失败，请检查目录和剩余空间' : problem.message || '请重试';
        this.canRetry = true;
      }
      if (checking || (problem.storageFault && !problem.message)) this.message = '请检查所选存储设备和目录权限';
      // A failed integrity check must start at byte zero. Network interruption
      // keeps the descriptor and exact offset for retry in the current session.
      if (!unsafe && !this.stop && this.canRetry && !this.needsAck &&
        (this.output.offset === this.file.bytes || (this.output.offset === 0 && this.task?.state === 'ready') ||
          checking || problem.storageFault || (error as BusinessError).code)) {
        await this.cleanup();
        this.bytes = 0;
        this.progress = 0;
        this.received = false;
        if (this.canRetry) await this.retire();
      }
      if (this.removable && this.task && !this.needsAck) await this.command('cancel').catch(() => {});
    } finally {
      if (this.removable || this.needsAck) await this.cleanup();
      this.config.log('下载任务 · ' + this.state);
    }
  }

  private async cleanup(): Promise<void> {
    if (!await this.output.release()) {
      this.clean = false;
      this.message = '暂存文件可能残留，请检查输出目录中的 MWB-*.part';
      this.removable = true;
      this.canRetry = false;
    }
  }

  async dispose(): Promise<void> {
    if (this.disposed) return;
    this.disposed = true;
    this.canRetry = false;
    this.removable = true;
    if (this.state === '取消中') {
      this.state = '已取消';
      this.message = this.products.length ? '已保存的文件保留' : '';
    }
    await this.cleanup();
    if (this.task && this.client.active && !this.needsAck) await this.command('cancel').catch(() => {});
  }
}
