import { BusinessError } from '@kit.BasicServicesKit';
import { appendDraft, canonical, RecordItem, Reference, references, ServiceItem } from '../core/Catalog';
import { defaultChoice, expectedDuration, plans, trackOrder } from '../core/DownloadPlan';
import { AMDLClient, DownloadSource } from './AMDLClient';
import { ArchiveClient, readReport } from './ArchiveClient';
import { HostedClient } from './HostedClient';
import { ArchiveSelection } from '../core/Archive';
import { delay, OutputIndex } from './DownloadFile';
import { DownloadJob } from './DownloadJob';
import { Settings } from './Settings';

function readable(error: Error, fallback: string = '未能读取服务信息，请检查连接'): string {
  if ((error as BusinessError).code || !error.message || !/^[\u3400-\u9fff]/.test(error.message)) {
    return fallback;
  }
  return error.message;
}

@ObservedV2
export class Downloads {
  @Trace fingerprint: string = '';
  @Trace endpoint: string = '';
  @Trace connected: boolean = false;
  @Trace desktopSession: boolean = false;
  @Trace desktopReady: boolean = false;
  @Trace count: number = 0;
  @Trace pairing: boolean = false;
  @Trace reading: boolean = false;
  @Trace reportCount: number = 0;
  @Trace reportMode: boolean = false;
  @Trace hosted: boolean = false;
  @Trace catalogueLink: boolean = false;
  private loading?: HostedClient;
  @Trace reportSkipped: number = 0;
  @Trace local: boolean = false;
  private stopReading: boolean = false;
  private report?: ArchiveSelection;
  @Trace busy: boolean = false;
  @Trace message: string = '';
  @Trace failure: boolean = false;
  @Trace draft: string = '';
  @Trace term: string = '';
  @Trace source: string = '';
  @Trace category: number = 0;
  @Trace modes: string[] = ['original'];
  @Trace rows: ServiceItem[] = [];
  @Trace total: number = 0;
  @Trace omitted: number = 0;
  @Trace selected: string[] = [];
  @Trace jobs: DownloadJob[] = [];
  @Trace current?: DownloadJob;
  @Trace showQueue: boolean = false;
  @Trace links: boolean = false;
  @Trace actions: boolean = false;
  @Trace pendingSelection: number = 0;
  private targets: Reference[] = [];
  private catalogue: RecordItem[] = [];
  private queryText: string = '';
  private querySource: string = '';
  private queryKind: string = '';
  private client?: DownloadSource;
  private pending?: AMDLClient;
  private generation: number = 0;
  private closed: boolean = false;
  private config: Settings;
  cache: string = '';
  checkAfterFailure?: () => Promise<void>;
  sourceCleared?: () => void;

  constructor(settings: Settings) {
    this.config = settings;
  }

  @Computed get chosen(): ServiceItem[] {
    const ids = new Set<string>(this.selected);
    return this.rows.filter((row: ServiceItem) => ids.has(row.asset_id));
  }

  @Computed get unfinished(): boolean {
    return !!this.current || this.jobs.some((j: DownloadJob) => j.remaining);
  }

  @Computed get retryable(): number {
    return this.jobs.filter((j: DownloadJob) => j.canRetry).length;
  }

  @Computed get done(): number {
    return this.jobs.filter((j: DownloadJob) => j.state === '已完成' || j.state === '已跳过').length;
  }

  status(text: string, failure: boolean = false): void {
    this.message = text;
    this.failure = failure;
  }

  beginReport(link: boolean): boolean {
    if (this.actions || this.pairing || this.connected || this.closed || this.reading) return false;
    this.clearIdentity();
    this.reportMode = true;
    this.report = undefined;
    this.hosted = link;
    this.catalogueLink = link;
    this.reportCount = 0;
    this.status('');
    return true;
  }

  async selectReport(uri: string): Promise<void> {
    if (!this.beginReport(false)) return;
    try {
      const report = await readReport(uri);
      if (this.closed) return;
      this.report = report;
      this.hosted = report.hosted.length > 0;
      this.reportCount = this.hosted ? report.hosted.length : report.entries.length;
      this.status(this.hosted ? 'HTTPS 清单 · ' + this.reportCount.toString() + ' 首。核对时将逐首查询首字节和长度。' :
        '已读到 ' + this.reportCount.toString() + ' 份成品，请选择存放这些文件的目录');
    } catch (error) {
      this.status(readable(error as Error, '无法读取任务报告或成品清单'), true);
    }
  }

  cancelRead(): void {
    this.stopReading = true;
    this.loading?.close();
  }

  async selectFolder(uri: string): Promise<void> {
    if (!this.hosted) await this.readSource(uri, '');
  }

  async selectHosted(address: string, token: string): Promise<void> {
    if (this.hosted) await this.readSource(address, token);
  }

  private async readSource(uri: string, token: string): Promise<void> {
    if ((!this.report && !this.catalogueLink) || this.actions || this.pairing || this.connected ||
      this.closed || this.reading) return;
    this.reading = true;
    this.stopReading = false;
    let selection = this.report;
    const check = (): void => {
      if (this.closed || this.stopReading) throw new Error('核对已取消');
    };
    let total = this.reportCount;
    const progress = (n: number): void => {
      this.status((this.hosted ? '核对可下载歌曲 · ' : '核对文件内容 · ') + (n + 1).toString() + ' / ' + total.toString());
    };
    let archive: DownloadSource | undefined;
    try {
      let count = 0;
      if (this.hosted) {
        const remote = new HostedClient(uri, token, this.catalogueLink);
        this.loading = remote;
        archive = remote;
        if (this.catalogueLink) {
          this.status('正在读取在线清单…');
          selection = await remote.catalogue();
          check();
          total = selection.hosted.length;
        }
        if (!selection) throw new Error('请选择远程清单');
        count = await remote.load(selection.hosted, check, progress);
      } else {
        if (!selection) throw new Error('请选择任务报告');
        const local = new ArchiveClient(uri);
        archive = local;
        count = await local.load(selection, check, progress);
      }
      check();
      this.loading = undefined;
      this.client = archive;
      this.local = !this.hosted;
      this.connected = true;
      this.count = count;
      this.reportSkipped = selection.omitted + total - count;
      this.report = undefined;
      this.reportCount = 0;
      this.config.log((this.hosted ? '已核对 HTTPS 文件源 · ' : '已核对本地成品 · ') + count.toString() + ' 份，跳过 ' + this.reportSkipped.toString() + ' 项');
      this.status('');
      if (this.pendingSelection) await this.search(false, this.targets);
      else if (!this.links) await this.search();
    } catch (error) {
      archive?.close();
      if (!this.closed) this.status(this.stopReading ? '核对已取消，未写入文件' :
        readable(error as Error, this.hosted ? '无法核对文件，请检查 HTTPS 来源' : '无法核对文件，请检查成品目录'), !this.stopReading);
    } finally {
      this.loading = undefined;
      this.reading = false;
    }
  }

  clearIdentity(): void {
    if (this.connected || this.pairing || this.actions || this.reading || this.closed) return;
    this.pending?.close();
    this.pending = undefined;
    this.desktopReady = false;
    this.fingerprint = '';
    this.endpoint = '';
    if (!this.reportMode) this.status('');
  }

  identify(data: ArrayBuffer, desktop: boolean = false): void {
    if (this.connected || this.pairing || this.actions || this.reading || this.closed) return;
    this.clearIdentity();
    const next = new AMDLClient(data);
    this.reportMode = false;
    this.hosted = false;
    this.catalogueLink = false;
    this.report = undefined;
    this.reportCount = 0;
    this.pending = next;
    this.fingerprint = next.fingerprint;
    this.endpoint = next.endpoint;
    this.status(desktop ? '请先检查本机服务是否可用。检查时不会发送配对码。' : '请核对服务窗口显示的指纹，再输入配对码');
  }

  async checkDesktop(): Promise<void> {
    const client = this.pending;
    if (!client || this.reading || this.pairing || this.connected || this.actions || this.closed) return;
    this.pairing = true;
    this.desktopReady = false;
    this.status('正在检查本机服务和连接文件…');
    try {
      await client.health(true);
      if (this.closed || this.pending !== client) return;
      this.desktopReady = true;
      this.status('已连通本机服务。请核对终端里的指纹，再输入最新的六位配对码。');
    } catch (error) {
      if (!this.closed && this.pending === client) this.status(readable(error as Error), true);
    } finally {
      this.pairing = false;
    }
  }

  async pair(pin: string, desktop: boolean = false): Promise<void> {
    const client = this.pending;
    if (!client || this.reading || this.pairing || this.connected || this.closed || (desktop && !this.desktopReady)) return;
    this.pairing = true;
    this.status('正在连接…');
    try {
      const count = await client.pair(pin.trim(), desktop);
      if (this.closed || this.pending !== client) return;
      this.pending = undefined;
      this.client = client;
      this.desktopReady = false;
      this.desktopSession = client.desktopSession;
      this.connected = true;
      this.count = count;
      this.status('已连接 · ' + count.toString() + ' 首');
      this.config.log('下载服务已连接');
      if (this.pendingSelection) await this.search(false, this.targets);
      else if (!this.links) await this.search();
    } catch (error) {
      if (!this.closed) this.status(readable(error as Error), true);
    } finally {
      this.pairing = false;
    }
  }

  private clearRows(): void {
    this.rows = [];
    this.total = 0;
    this.omitted = 0;
    this.selected = [];
  }

  invalidate(): void {
    ++this.generation;
    this.busy = false;
    this.clearRows();
    this.targets = [];
    this.catalogue = [];
    this.pendingSelection = 0;
    this.status('');
  }

  setLinks(links: boolean): void {
    this.links = links;
    this.invalidate();
  }

  // Windows appends the selected links to the visible draft, but starts only the
  // current selection. An unrelated draft is never silently searched or run.
  prepare(refs: Reference[], catalogue: RecordItem[]): void {
    if (!refs.length || refs.length > 50) throw new Error('一次请选择 1 到 50 项，整张专辑可以直接选专辑');
    this.draft = appendDraft(this.draft, refs);
    this.setLinks(true);
    this.showQueue = false;
    this.source = '';
    this.targets = refs.slice();
    this.catalogue = catalogue.slice();
    this.pendingSelection = refs.length;
    if (this.connected) this.search(false, this.targets);
    else this.status('已保留所选链接，连接后只查询本次选择的内容');
  }

  async search(more: boolean = false, selection?: Reference[]): Promise<void> {
    const client = this.client;
    if (this.busy || this.actions || this.closed) return;
    const request = ++this.generation;
    if (!more) {
      this.clearRows();
      this.pendingSelection = 0;
      this.queryText = this.links ? '' : this.term.trim();
      this.queryKind = this.links ? '' : ['', 'song', 'album', 'artist'][this.category];
      this.querySource = this.source;
      try {
        this.targets = selection ?? (this.links ? references(this.draft) : []);
        if (this.links && !this.targets.length) throw new Error('请先粘贴 Apple Music 链接');
        if (this.queryText.length > 160 || /https?:\/\//i.test(this.queryText)) throw new Error('请使用链接框，或输入较短的关键词');
      } catch (error) {
        this.status(readable(error as Error), true);
        return;
      }
    }
    if (!client?.active) {
      this.pendingSelection = this.targets.length;
      if (this.connected) await this.expired();
      else this.status('请先连接下载服务', true);
      return;
    }
    this.busy = true;
    this.status('正在查询可下载的歌曲…');
    const refs = this.targets;
    const list = this.rows.slice();
    const start = list.length;
    let total = 0;
    let omitted = 0;
    try {
      do {
        const page = await client.query(this.queryText, refs, this.queryKind, this.querySource, list.length);
        if (this.closed || request !== this.generation) return;
        if (list.length && (total || this.total) !== page.total) throw new Error('曲库已变化，请重新检索');
        total = page.total;
        omitted = page.unmatched;
        for (const row of page.items) {
          if (list.some((old: ServiceItem) => old.asset_id === row.asset_id)) throw new Error('曲目重复，请重新查询');
          list.push(row);
        }
      } while (refs.length && list.length < total && list.length - start < 500);
      const ordered = trackOrder(list, refs);
      this.rows = ordered;
      this.total = total;
      this.omitted = omitted;
      if (refs.length) {
        const previous = new Set<string>(list.slice(0, start).map((i: ServiceItem) => i.asset_id));
        this.selected = this.selected.concat(defaultChoice(ordered).filter((id: string) => !previous.has(id)));
      }
      this.status(!total ? '当前来源未找到可下载的歌曲' : (selection ? '仅查询了本次选择的 ' + refs.length.toString() + ' 项' :
        (omitted ? omitted.toString() + ' 条链接没有匹配的歌曲' : '')));
    } catch (error) {
      if (this.closed || request !== this.generation) return;
      if (!client.active) await this.expired();
      else this.status(readable(error as Error), true);
    } finally {
      if (request === this.generation) this.busy = false;
    }
  }

  async available(refs: Reference[], current: () => boolean): Promise<string[]> {
    const client = this.client;
    if (!client?.active) throw new Error('请先连接下载服务');
    const hits: string[] = [];
    for (let i = 0; i < refs.length; i += 50) {
      if (client !== this.client || !current()) throw new Error('查询已取消');
      const group = refs.slice(i, i + 50);
      const counts = await client.availability(group);
      counts.forEach((count: number, index: number) => {
        if (count > 0) hits.push(canonical(group[index]));
      });
    }
    if (client !== this.client || !client.active) throw new Error('下载服务已断开');
    return hits;
  }

  toggle(row: ServiceItem): void {
    const id = row.asset_id;
    this.selected = this.selected.includes(id) ? this.selected.filter((k: string) => k !== id) : this.selected.concat([id]);
  }

  selectAll(): void {
    this.selected = this.selected.length === this.rows.length ? [] : this.rows.map((item: ServiceItem) => item.asset_id);
  }

  toggleMode(id: string): void {
    const ids = this.modes.filter((mode: string) => mode !== id);
    if (this.modes.length === ids.length) {
      // Only one AAC bitrate is useful in the same batch.
      this.modes = (id.startsWith('aac_') ? ids.filter((mode: string) => !mode.startsWith('aac_')) : ids).concat([id]);
    } else this.modes = ids;
  }

  enqueue(): void {
    const client = this.client;
    if (this.closed || this.actions || this.busy || !client?.active) {
      if (client && !client.active) this.expired();
      return;
    }
    const items = this.chosen;
    if (!this.config.output || !items.length || !this.modes.length) return;
    if (items.length + this.jobs.length > 1000) {
      this.status('一次最多保留 1000 首任务，请清理已结束的任务或缩小选择范围', true);
      return;
    }
    const batch: DownloadJob[] = [];
    const index = new OutputIndex();
    let duplicates = 0;
    let unsupported = 0;
    for (const item of items) {
      if (this.jobs.some((j: DownloadJob) => j.remaining && j.file.asset_id === item.asset_id)) {
        duplicates++;
        continue;
      }
      try {
        plans(item, this.modes);
        batch.push(new DownloadJob(client, item, this.modes, this.config, index,
          expectedDuration(item, this.targets, this.catalogue)));
      } catch (_) {
        unsupported++;
      }
    }
    if (unsupported) {
      this.status(unsupported.toString() + ' 首无法按所选格式转码，请选择原文件或只选无损音源', true);
      return;
    }
    if (!batch.length) {
      this.status('所选歌曲已在队列中');
      return;
    }
    this.jobs = this.jobs.concat(batch);
    this.config.log('加入下载队列 · ' + batch.length.toString() + ' 首');
    this.selected = [];
    this.showQueue = true;
    this.status(duplicates ? '已略过队列中重复的 ' + duplicates.toString() + ' 首' : '');
    this.next();
  }

  private async next(): Promise<void> {
    if (this.current || this.closed || this.actions || !this.connected) return;
    const job = this.jobs.find((j: DownloadJob) => j.state === '等待中');
    if (!job) return;
    this.current = job;
    try {
      await job.execute(this.cache);
      if (job.canRetry && !this.closed) await this.checkAfterFailure?.();
    } finally {
      this.current = undefined;
      if (!this.jobs.some((other: DownloadJob) => other.output.index === job.output.index && other.state === '等待中')) {
        job.output.index.release();
      }
    }
    if (this.closed || this.actions) return;
    if (this.client && !this.client.active) await this.expired();
    else this.next();
  }

  retry(job?: DownloadJob): void {
    if (!this.connected || this.closed || this.actions) return;
    if (!this.client?.active) {
      this.expired();
      return;
    }
    let moved = false;
    for (const item of this.jobs) {
      if ((job && item !== job) || !item.canRetry) continue;
      if (item.output.identity !== this.config.outputKey || item.output.destination !== this.config.output) {
        moved = true;
        continue;
      }
      item.reset();
    }
    this.status(moved ? '请选择原输出目录，或重新查询后新建任务' : '', moved);
    this.next();
  }

  async cancel(job: DownloadJob): Promise<void> {
    if (this.actions || !job.remaining) return;
    job.cancel();
    if (job !== this.current) await job.dispose();
  }

  clearFinished(): void {
    this.jobs = this.jobs.filter((job: DownloadJob) => job.remaining);
  }

  private async expired(): Promise<void> {
    if (this.actions || this.closed) return;
    await this.disconnect();
    this.status('连接已过期，请重新配对并检索', true);
  }

  async cancelAndWait(): Promise<void> {
    const jobs = this.jobs.filter((item: DownloadJob) => item.remaining);
    for (const job of jobs) job.cancel();
    while (this.current) await delay(60);
    for (const job of jobs) {
      if (job.remaining) await job.dispose();
    }
  }

  async disconnect(): Promise<void> {
    if (this.actions) return;
    this.actions = true;
    this.connected = false;
    this.desktopSession = false;
    this.desktopReady = false;
    this.catalogue = [];
    this.sourceCleared?.();
    ++this.generation;
    this.busy = false;
    this.clearRows();
    const client = this.client;
    this.client = undefined;
    const local = this.local;
    const hosted = this.hosted;
    this.local = false;
    this.reportMode = false;
    this.hosted = false;
    this.catalogueLink = false;
    this.reportSkipped = 0;
    this.count = 0;
    this.fingerprint = '';
    this.endpoint = '';
    this.status('');
    try {
      await this.cancelAndWait();
      if (client) await client.disconnect();
      if (!this.closed && client instanceof AMDLClient && client.desktopSession) {
        this.status(client.disconnectConfirmed ? '本机服务已确认断开，正在退出。' :
          '工作台已断开，未收到服务确认。如终端仍在运行，请按 Ctrl+C 停止。', !client.disconnectConfirmed);
      }
    } finally {
      this.actions = false;
      this.config.log(local ? '已断开本地成品目录' : hosted ? '已断开 HTTPS 文件源' : '下载服务已断开');
    }
  }

  close(): void {
    this.closed = true;
    this.loading?.close();
    this.report = undefined;
    this.pending?.close();
    this.client?.close();
    this.cancelAndWait();
  }
}
