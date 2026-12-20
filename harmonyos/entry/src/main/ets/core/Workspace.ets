import nativeAudio from 'libworkbench.so';
import { common } from '@kit.AbilityKit';
import { fileIo as fs } from '@kit.CoreFileKit';
import { image } from '@kit.ImageKit';
import { BusinessError } from '@kit.BasicServicesKit';
import { Lifecycle } from '../adapters/Lifecycle';
import { fromRoot, LibraryLocations } from '../adapters/LibraryLocations';
import { LibraryRoot } from './Locations';
import { Settings } from '../adapters/Settings';
import { ReleaseCheck } from '../adapters/ReleaseCheck';
import { releasePage } from './Releases';
import { sweepShareCopies } from '../adapters/TransferStore';
import { SongInbox } from '../adapters/SongInbox';
import { SongShare } from '../adapters/SongShare';
import { Playback } from '../adapters/Playback';
import { Organizer } from '../adapters/Organizer';
import { AppleDirectory } from '../adapters/AppleDirectory';
import { Downloads } from '../adapters/Downloads';
import { DownloadJob } from '../adapters/DownloadJob';
import { connectionData } from '../adapters/DownloadFile';
import { Reference, shareURL } from './Catalog';
import { Queue } from '../adapters/Queue';
import { INPUT_DROP_TYPES, authorizeOutput, choose, directoryKey, dropUris, errorCode, filePath, FolderState, forgetOutput,
  PictureDraft, PictureRef, pickPicture, readCover, readSidecar, readTrack, folderName, walk } from '../adapters/Files';
import { ttml } from '../adapters/LyricReader';
import { Album, albums, emptyEdits, filterTracks, MusicLink, parseLinks, Track } from './Library';
import { DropPlan, Attachment, MatchSet } from './DropPlan';
import { TagMatches } from '../adapters/TagMatches';
import { CueSheet, cueTrack, parseCue } from './Cue';
import { Preset, presets, preset } from './Profiles';
import { matchJournal, RecoveryRow } from './Recovery';
import { shift } from './Lyrics';

export const PAGES: string[] = ['搜索与发现', '下载与任务', '本地转码', '标签与歌词', '音乐库', '扩展中心', '设置'];

@ObservedV2
export class Workspace {
  readonly matches: TagMatches = new TagMatches();
  private touched: boolean[] = [];
  private revision: number = 0;
  private folderPlan?: DropPlan;
  @Trace confirmDrop?: DropPlan;
  readonly organizer: Organizer = new Organizer();
  readonly settings: Settings = new Settings();
  readonly updates: ReleaseCheck = new ReleaseCheck(this.settings);
  readonly inbox: SongInbox = new SongInbox(this.settings);
  readonly sharing: SongShare = new SongShare(this.settings);
  readonly locations: LibraryLocations = new LibraryLocations(this.settings);
  readonly playback: Playback = new Playback(this.settings);
  readonly queue: Queue = new Queue(this.settings);
  readonly apple: AppleDirectory = new AppleDirectory();
  readonly downloads: Downloads = new Downloads(this.settings);
  @Trace showLocal: boolean = false;
  @Trace localSearch: boolean = false;
  @Trace guide: number = -1;
  @Trace page: number = 0;

  @Computed get writing(): boolean {
    return !!this.queue.current || !!this.downloads.current;
  }
  @Trace encoders: number = 0;
  @Trace width: number = 1100;
  @Trace height: number = 700;
  @Trace tracks: Track[] = [];
  @Trace converterBatch: string[] = [];
  @Trace importNumber: number = 0;
  @Trace focus?: Track;
  @Trace selected: string[] = [];
  @Trace cover?: image.PixelMap;
  @Trace picture?: PictureDraft;
  readonly inputDropTypes = INPUT_DROP_TYPES;
  @Trace dragging: boolean = false;
  @Trace scanning: boolean = false;
  @Trace picking: boolean = false;
  @Trace scanned: number = 0;
  @Trace status: string = '';
  @Trace query: string = '';
  @Trace format: string = '';
  @Trace sort: number = 0;
  @Trace byAlbum: boolean = false;
  @Trace albumKey: string = '';
  @Trace discovery: string = '';
  @Trace links: MusicLink[] = [];
  @Trace linkError: string = '';
  @Trace drafts: string[] = emptyEdits();
  @Trace sheet?: CueSheet;
  @Trace splitType: string = 'flac';
  @Trace lyricTab: boolean = false;
  @Trace preview: boolean = false;
  @Trace confirmFocus?: Track;
  @Trace confirmReset: boolean = false;
  @Trace confirmExit: boolean = false;
  @Trace exiting: boolean = false;
  private allowExit: boolean = false;
  @Trace showLog: boolean = false;
  @Trace draftSaved: boolean = false;
  private context?: common.UIAbilityContext;
  private cancelled: boolean = false;
  private disposed: boolean = false;
  private coverRequest: number = 0;
  private statusTimer: number = -1;

  @Computed get visible(): Track[] {
    if (this.page === 2 && this.converterBatch.length) {
      const index = new Map<string, Track>();
      this.tracks.forEach((track: Track) => index.set(track.uri, track));
      const batch: Track[] = [];
      for (const uri of this.converterBatch) {
        const track = index.get(uri);
        if (track) batch.push(track);
      }
      return batch;
    }
    const result = filterTracks(this.tracks, this.query, this.format, this.sort);
    if (!this.albumKey) return result;
    return result.filter((track: Track) => track.albumKey === this.albumKey);
  }

  @Computed get albumList(): Album[] {
    return albums(filterTracks(this.tracks, this.query, this.format, 2));
  }

  @Computed get formats(): string[] {
    const result: string[] = [''];
    for (const track of this.tracks) {
      if (!result.includes(track.info.format)) result.push(track.info.format);
    }
    return result;
  }

  @Computed get selectedUris(): Set<string> {
    return new Set<string>(this.selected);
  }

  @Computed get selectedTracks(): Track[] {
    const uris = this.selectedUris;
    return this.visible.filter((track: Track) => uris.has(track.uri));
  }

  @Computed get recoverable(): RecoveryRow[] {
    return matchJournal(this.settings.recovery, this.tracks, this.encoders);
  }

  @Computed get profiles(): Preset[] { return presets(this.encoders); }

  @Computed get activeProfile(): Preset { return preset(this.settings.profile); }

  @Computed get toConvert(): Track[] {
    const profile = this.activeProfile;
    if (profile.capability && !(this.encoders & profile.capability)) return [];
    const rate = this.settings.sampleRate;
    const depth = this.settings.bitDepth;
    return this.selectedTracks.filter((track: Track) => profile.accepts(track.info, rate, depth));
  }

  @Computed get changes(): number[] {
    const result: number[] = [];
    for (let i = 0; i < this.drafts.length; ++i) {
      const value = this.drafts[i].trim();
      if (value && value !== this.focus?.field(i)) result.push(i);
    }
    return result;
  }

  @Computed get lyrics(): string {
    return this.drafts[8] || this.focus?.field(8) || '';
  }

  @Computed get changeCount(): number {
    return this.changes.length + (this.picture ? 1 : 0);
  }

  @Computed get dirty(): boolean {
    return !this.draftSaved && (this.changeCount > 0 || this.drafts.some((value: string, i: number) =>
      !!this.touched[i] && value.trim() !== (this.focus?.field(i) ?? '')));
  }

  @Computed get writable(): boolean {
    return !!this.focus?.canEdit && !!this.focus.info.stamp && this.locations.connected(this.focus);
  }

  clearPicture(): void {
    this.revision++;
    const old = this.picture;
    this.picture = undefined;
    old?.preview.release().catch(() => {});
    this.draftSaved = false;
    this.preview = false;
  }

  resetDraft(): void {
    this.matches.close();
    this.touched = [];
    this.clearPicture();
    this.draftSaved = false;
    const original = emptyEdits();
    const active = this.focus;
    if (active) {
      for (let i = 0; i < original.length; ++i) original[i] = active.field(i);
    }
    this.drafts = original;
  }

  resolveSwitch(accept: boolean): void {
    const plan = this.confirmDrop;
    this.confirmDrop = undefined;
    const target = this.confirmFocus;
    this.confirmFocus = undefined;
    this.confirmReset = false;
    if (!accept) return;
    if (plan) {
      plan.approvedRevision = this.revision;
      this.acceptDrop(plan);
    } else if (target) this.focusOn(target, true);
    else this.resetDraft();
  }

  @Computed get compact(): boolean { return this.width < 925; }
  @Computed get narrow(): boolean { return this.width < 760; }

  async start(context: common.UIAbilityContext): Promise<void> {
    this.context = context;
    Lifecycle.inactive = () => {
      this.sharing.close();
      if (this.inbox.remaining) this.inbox.close();
    };
    Lifecycle.beforeClose = () => this.beforeClose();
    let visible = true;
    Lifecycle.visibility = (shown: boolean) => {
      visible = shown;
      if (shown && !this.disposed && !this.picking) this.locations.probe();
    };
    this.locations.shouldPoll = () => visible || this.scanning || !!this.queue.current ||
      this.playback.state === 'playing' || this.playback.preparingPreview || this.organizer.busy;
    Lifecycle.foreground = () => {
      if (!this.disposed && !this.picking) {
        this.queue.checkAfterReturn();
        this.locations.probe();
      }
    };
    Lifecycle.cleanup = () => this.close();
    this.locations.lost = (root: LibraryRoot) => this.onLibraryLost(root);
    this.queue.refreshSources = () => this.locations.probe();
    this.queue.sourceAvailable = (item: Track) => this.locations.connected(item);
    this.queue.cache = context.cacheDir;
    this.downloads.cache = context.cacheDir;
    this.downloads.sourceCleared = () => this.apple.unfilter();
    this.downloads.checkAfterFailure = () => this.queue.checkAfterReturn();
    this.playback.cache = context.cacheDir;
    this.sharing.cache = context.cacheDir;
    this.inbox.cache = context.cacheDir;
    sweepShareCopies(context.cacheDir).then(() => {
      if (!this.disposed) this.inbox.available = this.sharing.knock && !!Lifecycle.main;
    });
    this.queue.saved = (edits: string[], source: Track, picture?: PictureRef) => {
      if (this.focus !== source || this.picture?.ref.stamp !== picture?.stamp) return;
      // A completed copy leaves the source unchanged. Edits made during conversion stay dirty.
      if (this.drafts.every((value: string, i: number) => edits[i] ===
        (this.changes.includes(i) ? value.trim() : ''))) this.draftSaved = true;
    };
    this.settings.open(context);
    if (this.settings.autoUpdateReminder) this.updates.check(true);
    if (!this.settings.guideSeen && !this.settings.recovery.length && !this.settings.library) this.guide = 0;
    const previous = this.settings.unavailableOutput;
    if (previous && !this.settings.needsPicker) {
      this.picking = true;
      const grant = await authorizeOutput(previous, this.settings.outputKey, true);
      this.settings.remembered = grant !== FolderState.Unavailable;
      this.settings.verifiedGrant = grant === FolderState.Persistent;
      this.picking = false;
      if (this.disposed) return;
      if (this.settings.remembered) {
        this.settings.output = previous;
        this.settings.unavailableOutput = '';
      } else {
        this.settings.needsPicker = true;
        this.notify('无法确认上次的输出目录，请检查存储设备并重新选择');
      }
    }
    this.settings.log('工作台就绪');
    try {
      this.encoders = await nativeAudio.encoders();
      if (!this.disposed) this.settings.log('系统编码器 · AAC ' + ((this.encoders & 1) ? '可用' : '未列出') +
        ' · MP3 ' + ((this.encoders & 2) ? '可用' : '未列出'));
    } catch (_) {
      if (!this.disposed) this.settings.log('未能查询系统编码器');
    }
    // ArkUI can refresh @Computed after this continuation. Read the just-probed mask directly.
    if (!this.disposed && !presets(this.encoders).some((item: Preset) => item.id === this.settings.profile)) {
      this.settings.profile = 'flac';
      this.notify('设备未提供上次使用的编码器，已切换到 FLAC');
      this.settings.saveSoon();
    }
    const root = this.settings.library;
    if (!this.disposed && root) await this.reconnectLibrary(root);
    if (!this.disposed && this.settings.recovery.length) {
      this.go(1, true);
      this.settings.log('发现上次未确认完成的转码任务');
    }
  }

  private beforeClose(): boolean {
    if (this.allowExit || this.disposed) return false;
    if (this.exiting || this.confirmExit) return true;
    if (this.queue.current || this.downloads.unfinished || this.scanning || this.dirty) {
      this.confirmExit = true;
      return true;
    }
    if (this.downloads.connected && this.context) {
      this.exitAfterCancel();
      return true;
    }
    this.settings.save(true);
    return false;
  }

  async exitAfterCancel(): Promise<void> {
    if (this.exiting || !this.context) return;
    this.exiting = true;
    this.cancelScan();
    try {
      this.apple.cancel();
      await Promise.all([this.queue.cancelAndWait(), this.downloads.disconnect()]);
      this.settings.save(true);
      this.allowExit = true;
      await this.context.terminateSelf();
    } catch (_) {
      this.allowExit = false;
      this.confirmExit = false;
      this.exiting = false;
      this.notify('无法退出，请稍后重试');
    }
  }

  close(): void {
    if (this.disposed) return;
    this.disposed = true;
    this.cancelled = true;
    this.sharing.close();
    this.matches.clear();
    this.inbox.dispose();
    this.locations.close();
    this.queue.close();
    this.apple.cancel();
    this.updates.cancel();
    this.downloads.close();
    this.organizer.reset();
    this.playback.stop();
    this.coverRequest++;
    this.cover?.release().catch(() => {});
    this.clearPicture();
    if (this.statusTimer !== -1) clearTimeout(this.statusTimer);
    this.settings.save(true);
  }

  notify(message: string): void {
    this.status = message;
    if (this.statusTimer !== -1) clearTimeout(this.statusTimer);
    this.statusTimer = setTimeout(() => { this.status = ''; }, 5500);
  }

  endGuide(target: number = -1): void {
    this.guide = -1;
    this.settings.guideSeen = true;
    this.settings.save(true);
    if (target >= 0) this.go(target);
  }

  async viewUpdate(): Promise<void> {
    const url = releasePage(this.updates.tag);
    if (!url || !this.context) return;
    try {
      await this.context.openLink(url);
      this.updates.banner = false;
    } catch (_) {
      this.notify('无法打开发行说明，请检查系统浏览器');
    }
  }

  async openApple(ref: Reference): Promise<void> {
    if (!this.context) return;
    try {
      await this.context.openLink(shareURL(ref));
    } catch (_) {
      this.notify('无法打开 Apple Music，请检查系统浏览器');
    }
  }

  async filterAvailable(): Promise<void> {
    try {
      await this.apple.filter((refs: Reference[], current: () => boolean) => this.downloads.available(refs, current));
    } catch (error) {
      this.notify((error as Error).message);
    }
  }

  prepareDownload(refs: Reference[]): void {
    try {
      this.downloads.prepare(refs, this.apple.rows);
      this.go(1);
    } catch (error) {
      this.notify((error as Error).message);
    }
  }

  async chooseArchive(folder: boolean): Promise<void> {
    if (!this.context || this.picking || this.downloads.connected || this.downloads.pairing || this.downloads.reading) return;
    this.picking = true;
    try {
      const uris = await choose(this.context, folder, folder ? '' : 'report');
      if (!uris.length || this.disposed) return;
      if (folder) await this.downloads.selectFolder(uris[0]);
      else await this.downloads.selectReport(uris[0]);
    } catch (_) {
      this.downloads.status(folder ? '请重新选择存放成品的目录' : '请重新选择任务报告或成品清单', true);
    } finally {
      this.picking = false;
    }
  }

  async chooseConnection(desktop: boolean = false): Promise<void> {
    if (!this.context || this.picking || this.downloads.connected || this.downloads.pairing || this.downloads.reading) return;
    this.picking = true;
    try {
      const uris = await choose(this.context, false, 'amdl');
      if (!uris.length || this.disposed) return;
      const data = await connectionData(uris[0]);
      if (!this.disposed) this.downloads.identify(data, desktop);
    } catch (_) {
      this.downloads.clearIdentity();
      this.downloads.reportMode = false;
      this.downloads.status('请重新选择下载服务生成的 JSON 连接文件', true);
    } finally {
      this.picking = false;
    }
  }

  async importJob(job?: DownloadJob): Promise<void> {
    if (this.picking || this.scanning || this.disposed) return;
    this.picking = true;
    const jobs = job ? [job] : this.downloads.jobs.filter((j: DownloadJob) =>
      j.state === '已完成' || j.state === '已跳过');
    try {
      const uris = new Set<string>();
      for (const current of jobs) {
        for (const item of current.products) {
          if (this.disposed) return;
          if (uris.has(item.uri)) continue;
          if (!await item.unchanged()) {
            this.notify('有成品已移走或更改，请检查目录后再加入音乐库');
            return;
          }
          uris.add(item.uri);
        }
      }
      if (!this.disposed && uris.size) await this.importUris(Array.from(uris));
    } finally {
      this.picking = false;
    }
  }

  go(index: number, local: boolean = false): void {
    if (this.guide >= 0) return;
    if (index === 1) this.showLocal = local;
    if (this.page !== index) {
      this.converterBatch = [];
      this.inbox.close();
      this.sharing.close();
      this.organizer.reset();
    }
    this.page = index;
    this.showLog = false;
    this.status = '';
  }

  acceptPhone(): void {
    if (this.disposed || this.scanning || this.picking || this.page !== 4) return;
    const song = this.inbox.take();
    if (!song) return;
    this.organizer.reset();
    this.query = '';
    this.format = '';
    this.albumKey = '';
    this.byAlbum = false;
    this.tracks = this.tracks.concat([song]);
    this.selected = [song.uri];
    this.focusOn(song);
    this.settings.log('手机传入 · 临时添加 1 首');
    this.notify('仅本次使用 · 要长期保留，请用「整理」另存副本');
  }

  async browse(folder: boolean, multiFolder: boolean = false): Promise<void> {
    if (!this.context || this.picking || this.scanning) return;
    this.picking = true;
    try {
      const uris = await choose(this.context, folder, '', multiFolder);
      if (folder && uris.length) await this.proposeLibraries(uris, multiFolder);
      else if (uris.length) await this.importUris(uris);
    } catch (error) {
      this.notify((folder ? '未能打开音乐库，请检查目录和授权' : '未能打开选择器') + errorCode(error as BusinessError));
    } finally {
      this.picking = false;
    }
  }

  async appendLibrary(): Promise<void> {
    if (!this.context || this.picking || this.scanning || !this.locations.proposal) return;
    this.picking = true;
    this.locations.choiceError = '';
    try {
      const additions = await choose(this.context, true, '', true);
      if (additions.length && this.locations.proposal) await this.proposeLibraries(additions, true, true);
    } catch (_) {
      this.locations.choiceError = '无法添加文件夹，请检查访问权限';
    } finally {
      this.picking = false;
    }
  }

  cancelLibraryChoice(): void {
    this.folderPlan = undefined;
    this.locations.clearChoice();
  }

  private async proposeLibraries(uris: string[], multi: boolean = true, append: boolean = false,
    plan?: DropPlan): Promise<void> {
    const roots: LibraryRoot[] = append ? this.locations.choices.slice() : [];
    const seen = new Set<string>(roots.map((choice: LibraryRoot) => choice.uri));
    for (const uri of uris) {
      if (this.disposed) return;
      if (seen.has(uri)) continue;
      seen.add(uri);
      // Do not bind a picker selection to a replacement disk after confirmation.
      roots.push(await this.locations.identify(uri));
    }
    if (this.disposed || !roots.length) return;
    if (append) {
      if (roots.length === this.locations.choices.length) this.locations.choiceError = '此文件夹已在本次选择中';
      this.locations.choices = roots;
      return;
    }
    const current = roots.find((item: LibraryRoot) => this.settings.library?.matches(item) === true);
    if (current && roots.length === 1) {
      if (await this.locations.use(current, true)) await this.importUris([current.uri].concat(plan?.audio ?? []), [current], plan);
    } else {
      this.folderPlan = plan;
      this.locations.extendable = multi;
      this.locations.choices = roots;
      this.locations.proposal = current ?? roots[0];
    }
  }

  async acceptLibrary(remember: boolean): Promise<void> {
    const root = this.locations.proposal;
    if (!root || this.picking || this.scanning) return;
    const choices = this.locations.choices;
    const plan = this.folderPlan;
    this.cancelLibraryChoice();
    this.picking = true;
    try {
      const accepted: LibraryRoot[] = [];
      for (const choice of choices) {
        if (this.disposed) return;
        if (await this.locations.use(choice, remember && choice.matches(root))) accepted.push(choice);
      }
      if (!accepted.length || this.disposed) return;
      await this.importUris(accepted.map((item: LibraryRoot) => item.uri).concat(plan?.audio ?? []), accepted, plan);
      if (remember && accepted.some((item: LibraryRoot) => root.matches(item)) && !this.settings.library?.matches(root)) {
        this.notify('本次可读取，系统未授予持久权限。原默认音乐库保持不变。');
      }
    } catch (_) {
      this.notify('无法使用该音乐库，请检查目录权限');
    } finally {
      this.picking = false;
    }
  }

  async reconnectLibrary(root: LibraryRoot): Promise<void> {
    if (this.picking || this.scanning || this.disposed) return;
    this.picking = true;
    try {
      if (await this.locations.reconnect(root) && !this.disposed) {
        await this.importUris([root.uri], [root]);
      }
    } finally {
      this.picking = false;
    }
  }

  private onLibraryLost(root: LibraryRoot): void {
    this.matches.clear();
    const belongs = (item: Track): boolean => fromRoot(item, root);
    this.organizer.reset();
    this.sharing.close();
    if (this.playback.track && belongs(this.playback.track)) this.playback.stop();
    this.queue.disconnectSource(root);
    if (this.sheet && belongs(this.sheet.source)) this.sheet = undefined;
    this.tracks = this.tracks.filter((item: Track) => !belongs(item));
    const retained = new Set<string>(this.tracks.map((item: Track) => item.uri));
    this.selected = this.selected.filter((uri: string) => retained.has(uri));
    this.converterBatch = this.converterBatch.filter((uri: string) => retained.has(uri));
    if (this.focus && belongs(this.focus) && !this.dirty) {
      this.focus = undefined;
      this.resetDraft();
      this.coverRequest++;
      this.cover?.release().catch(() => {});
      this.cover = undefined;
      if (this.tracks.length) this.focusOn(this.tracks[0]);
    }
    this.albumKey = '';
  }

  get dropHint(): string {
    if (this.page === 2) return '拖入音频、文件夹或 CUE';
    if (this.page === 3) return '拖入音频、文件夹、歌词或封面';
    return '拖入音频或文件夹';
  }

  hover(event: DragEvent): void {
    if (this.guide >= 0) return;
    this.dragging = true;
    event.dragBehavior = DragBehavior.COPY;
  }

  async drop(event: DragEvent, field: boolean = false): Promise<void> {
    this.dragging = false;
    const uris = dropUris(event);
    if (field && !uris.length) return;
    event.dragBehavior = DragBehavior.COPY;
    event.setResult(DragResult.DRAG_FAILED);
    if (this.guide >= 0 || this.picking || this.scanning || this.disposed || this.confirmDrop || this.confirmFocus ||
      this.confirmExit || this.confirmReset || this.locations.proposal || this.locations.missing) return;
    if (!uris.length) {
      this.notify(this.dropHint);
      return;
    }
    // This acknowledges a URI handoff, never a move or a write. Decoding and authorization can still fail.
    event.setResult(DragResult.DRAG_SUCCESSFUL);
    const plan = new DropPlan(this.page);
    this.picking = true;
    try {
      for (const uri of uris) {
        if (this.disposed) return;
        let folder = false;
        try {
          const stat = await fs.lstat(filePath(uri));
          if (stat.isSymbolicLink()) { plan.skipped++; continue; }
          folder = stat.isDirectory();
        } catch (_) {
          // Another application's URI grant can be readable even when its absolute path is not.
        }
        plan.add(uri, folderName(uri), folder);
      }
    } finally {
      this.picking = false;
    }
    if (this.disposed || plan.page !== this.page) return;
    if (plan.hasMusic && this.dirty) {
      this.confirmDrop = plan;
      return;
    }
    await this.acceptDrop(plan);
  }

  private async acceptDrop(plan: DropPlan): Promise<void> {
    if (this.picking || this.scanning || this.disposed) return;
    this.picking = true;
    try {
      if (plan.folders.length) {
        await this.proposeLibraries(plan.folders, true, false, plan);
      } else if (plan.audio.length) {
        await this.importUris(plan.audio, [], plan);
      } else if (plan.extras.length && this.focus) {
        const targets = plan.extras.length === 1 || !this.selectedTracks.length ? [this.focus] : this.selectedTracks;
        this.offerMatches(targets, plan, true);
      } else if (plan.cues.length) {
        await this.reviewCue(plan.cues, this.focus ? [this.focus] : []);
      } else {
        this.notify(plan.extras.length ? '请先拖入要匹配的音频，或同时拖入音频和附件' : this.dropHint);
      }
    } catch (_) {
      this.notify('无法读取拖放内容，请检查文件授权或使用“添加文件”');
    } finally {
      this.picking = false;
    }
  }

  private offerMatches(tracks: Track[], plan: DropPlan, manual: boolean): void {
    const batch = new MatchSet(tracks, plan.extras, manual);
    this.matches.batch = batch;
    if (!batch.rows.length) return;
    if (plan.extras.length && batch.unmatched === plan.extras.length) {
      this.notify('附件未匹配到唯一曲目，请核对文件名或单独拖入');
    }
    if (this.focus && batch.byUri.has(this.focus.uri) && !this.confirmFocus) this.reviewMatch();
    else this.notify('已准备本地匹配，请选择本批曲目');
  }

  reviewMatch(): void {
    const track = this.focus;
    if (!track || !this.locations.connected(track)) return;
    this.preview = false;
    this.matches.open(track);
    this.refreshMatch();
  }

  refreshMatch(): void {
    this.matches.refresh(this.tracks, this.drafts, this.touched, !!this.picture);
  }

  async applyMatch(): Promise<void> {
    const match = this.matches;
    const track = this.focus;
    if (!track || match.row?.track !== track || !match.reviewing || match.busy || this.picking || !this.writable) return;
    const result = match.result;
    const picture = match.picture;
    if (picture) await this.addPicture(picture.uri);
    if (this.disposed || this.focus !== track || match.result !== result || !this.writable) return;
    let count = picture && this.picture?.ref.uri === picture.uri ? 1 : 0;
    result.values.forEach((value: string, i: number) => {
      if (value && !this.touched[i] && !this.drafts[i].trim() && !track.info.fields[i].length) {
        this.draft(i, value);
        count++;
      }
    });
    if (count) {
      this.lyricTab = !!result.values[8] && count === 1;
      this.matches.close();
      this.notify('已填入编辑稿 ' + count.toString() + ' 项，原件未改动' +
        (picture && !this.picture ? ' · 封面读取失败' : ''));
    }
  }

  private async reviewCue(cues: Attachment[], tracks: Track[]): Promise<void> {
    this.sheet = undefined;
    if (cues.length !== 1) {
      this.notify('一次只可预览一个 CUE，请单独拖入');
      return;
    }
    if (!tracks.length) {
      this.notify('请一起拖入 CUE 和对应的 WAV 或 FLAC 整轨文件');
      return;
    }
    const cue = cues[0];
    const current = this.focus;
    try {
      const raw = await readSidecar(cue.uri, true);
      if (this.disposed || this.focus !== current || this.page !== 2) return;
      const source = cueTrack(raw, tracks);
      if (!this.locations.connected(source)) return;
      const sheet = parseCue(source, cue.uri, raw, cue.name);
      this.focusOn(source);
      if (this.focus !== source) return;
      this.sheet = sheet;
      this.settings.log('分轨表已载入 · ' + sheet.parts.length.toString() + ' 轨');
    } catch (error) {
      const cause = error as BusinessError;
      this.notify(cause.code ? '无法打开分轨表' + errorCode(cause) : cause.message || '分轨表读取失败');
    }
  }

  private async importUris(uris: string[], roots: LibraryRoot[] = [], dropped?: DropPlan): Promise<void> {
    const batch = dropped ?? new DropPlan(this.page);
    this.organizer.reset();
    this.scanning = true;
    this.scanned = 0;
    this.cancelled = false;
    let skipped = batch.skipped;
    const index = new Map<string, Track>();
    const added: Track[] = [];
    const seen = new Set<string>();
    const approved = new Map<string, LibraryRoot>();
    roots.forEach((item: LibraryRoot) => approved.set(item.uri, item));
    let scanningRoot: LibraryRoot | undefined = undefined;
    this.tracks.forEach((track: Track) => index.set(track.uri, track));
    const visit = async (uri: string): Promise<void> => {
      if (this.cancelled || seen.has(uri)) return;
      seen.add(uri);
      try {
        const track = await readTrack(uri);
        if (scanningRoot) {
          track.libraryUri = scanningRoot.uri;
          track.libraryKey = scanningRoot.key;
          if (!this.locations.connected(track)) return;
        }
        index.set(track.uri, track);
        added.push(track);
      } catch (error) {
        skipped++;
        if (skipped === 1) this.settings.log('文件读取失败' + errorCode(error as BusinessError));
      }
      this.scanned++;
    };
    try {
      for (const uri of uris) {
        if (this.cancelled) break;
        try {
          scanningRoot = approved.get(uri);
          if (scanningRoot) {
            skipped += await walk(uri, () => this.cancelled, visit, batch.page === 3 ?
              (path: string, name: string) => { batch.add(path, name, false, true); } : undefined);
          } else {
            await visit(uri);
          }
        } catch (_) {
          skipped++;
        }
      }
    } finally {
      this.scanning = false;
      if (!this.disposed) {
        const list: Track[] = [];
        index.forEach((t: Track) => {
          const refreshed = approved.get(t.libraryUri);
          if (this.locations.connected(t) && (!refreshed || this.cancelled || skipped > 0 ||
            !fromRoot(t, refreshed) || seen.has(t.uri))) list.push(t);
        });
        this.tracks = list;
        const connected = added.filter((item: Track) => this.locations.connected(item));
        if (connected.length) {
          this.query = '';
          this.format = '';
          this.albumKey = '';
          this.byAlbum = false;
          this.selected = connected.map((t: Track) => t.uri);
          this.converterBatch = dropped && this.page === 2 && batch.page === 2 ? this.selected.slice() : [];
          this.importNumber++;
          this.matches.clear();
          this.focusOn(connected[0], batch.approvedRevision === this.revision);
          const reviewing = this.page === 1 && this.settings.recovery.length > 0;
          if (this.page !== 2 && this.page !== 3 && !reviewing) this.go(4);
        }
        const message = (this.cancelled ? '已停止' : '导入完成') + ' · 读取 ' + added.length.toString() +
          ' 首' + (skipped ? '，跳过 ' + skipped.toString() + ' 项' : '');
        this.settings.log(message);
        this.notify(message);
        if (dropped && this.page === 2 && (!connected.length || this.cancelled)) {
          this.sheet = undefined;
          this.converterBatch = [];
          this.selected = [];
        }
        if (!this.cancelled && connected.length && this.page === batch.page && !this.confirmFocus) {
          if (this.page === 3 && (dropped || batch.extras.length)) {
            if (skipped > batch.skipped && batch.extras.length) {
              this.notify('部分文件未能读取，为避免错配，请单独拖入歌词或封面');
            } else this.offerMatches(connected, batch, false);
          } else if (this.page === 2 && batch.cues.length) {
            await this.reviewCue(batch.cues, connected);
          }
        }
      }
    }
  }

  cancelScan(): void { this.cancelled = true; }

  async chooseOutput(): Promise<void> {
    if (this.picking || !this.context || this.writing) return;
    this.picking = true;
    try {
      const paths = await choose(this.context, true);
      if (!paths.length) return;
      const key = await directoryKey(paths[0]);
      const previous = this.settings.output || this.settings.unavailableOutput;
      const grant = await authorizeOutput(paths[0], key, false, this.settings.library?.uri === paths[0]);
      const remember = grant !== FolderState.Unavailable;
      if (!remember && !await fs.access(filePath(paths[0]), fs.AccessModeType.WRITE)) {
        this.notify('当前目录不可写，请选择其他目录');
        return;
      }
      if (previous && previous !== paths[0] && (this.settings.remembered || this.settings.unavailableOutput)) {
        await forgetOutput(previous, this.settings.library?.uri === previous).catch(() => {
          this.settings.log('请在系统设置中检查旧目录授权');
        });
      }
      this.settings.unavailableOutput = '';
      this.settings.needsPicker = false;
      this.settings.outputKey = key;
      this.settings.output = paths[0];
      this.settings.remembered = remember;
      this.settings.verifiedGrant = grant === FolderState.Persistent;
      this.settings.log(remember ? '已记住输出目录' : '已选择临时输出目录');
      this.settings.save();
      this.notify(remember ? '输出目录已保存，使用前会复核访问权限' : '当前为临时授权，下次启动请重新选择');
    } catch (error) {
      this.notify('无法打开输出目录' + errorCode(error as BusinessError));
    } finally {
      this.picking = false;
    }
  }

  async clearOutput(): Promise<void> {
    if (this.writing || this.picking) return;
    this.picking = true;
    try {
      if (this.settings.remembered || this.settings.unavailableOutput) {
        const uri = this.settings.output || this.settings.unavailableOutput;
        await forgetOutput(uri, this.settings.library?.uri === uri);
      }
    } catch (_) {
      this.notify('未能撤销系统授权，请在系统设置中检查');
    } finally {
      this.picking = false;
    }
    this.settings.output = '';
    this.settings.outputKey = '';
    this.settings.needsPicker = false;
    this.settings.unavailableOutput = '';
    this.settings.remembered = false;
    this.settings.verifiedGrant = false;
    this.settings.save();
  }

  toggle(track: Track): void {
    if (this.selected.includes(track.uri)) {
      this.selected = this.selected.filter((uri: string) => uri !== track.uri);
    } else {
      this.selected = this.selected.concat([track.uri]);
    }
  }

  selectVisible(): void {
    const visible = this.visible.map((track: Track) => track.uri);
    const selected = new Set<string>(this.selected);
    const clear = visible.every((uri: string) => selected.has(uri));
    visible.forEach((uri: string) => {
      if (clear) selected.delete(uri);
      else selected.add(uri);
    });
    const result: string[] = [];
    selected.forEach((uri: string) => result.push(uri));
    this.selected = result;
  }

  focusOn(track: Track, discard: boolean = false): void {
    if (this.focus === track) return;
    this.sharing.close();
    if (!discard && this.dirty) {
      this.confirmFocus = track;
      return;
    }
    this.sheet = undefined;
    this.focus = track;
    this.resetDraft();
    this.loadCover(track);
  }

  private async loadCover(track: Track): Promise<void> {
    const id = ++this.coverRequest;
    const old = this.cover;
    this.cover = undefined;
    if (old) await old.release().catch(() => {});
    try {
      const picture = await readCover(track);
      if (id === this.coverRequest && !this.disposed) this.cover = picture;
      else if (picture) await picture.release();
    } catch (_) {
      this.settings.log('封面预览不可用');
    }
  }

  play(track?: Track): void {
    const target = track ?? this.playback.track ?? this.focus;
    if (target && this.locations.connected(target)) this.playback.toggle(target);
    else if (target) this.notify('音乐库已断开，请先重新连接');
  }

  step(delta: number, play: boolean): void {
    const tracks = this.page === 4 && this.visible.length ? this.visible : this.tracks;
    if (!tracks.length) return;
    const current = play ? (this.playback.track ?? this.focus) : this.focus;
    const index = tracks.findIndex((t: Track) => t.uri === current?.uri);
    const next = tracks[(index + delta + tracks.length) % tracks.length];
    this.focusOn(next);
    if (play && !this.confirmFocus) this.play(next);
  }

  async loadCue(): Promise<void> {
    const source = this.focus;
    if (this.picking || this.scanning || !this.context || !source || !source.canSplit) return;
    this.picking = true;
    try {
      const files = await choose(this.context, false, 'cue');
      if (!files.length || source !== this.focus) return;
      const uri = files[0];
      await this.reviewCue([new Attachment(uri, folderName(uri))], [source]);
    } catch (error) {
      const cause = error as BusinessError;
      this.notify(cause.code ? '无法打开分轨表' + errorCode(cause) : cause.message || '分轨表读取失败');
    } finally {
      this.picking = false;
    }
  }

  split(): void {
    if (!this.sheet || this.sheet.source !== this.focus || !this.settings.output) return;
    this.queue.split(this.sheet, this.splitType);
    this.sheet = undefined;
    this.go(1, true);
  }

  async previewArchive(chooseFolder: boolean = false): Promise<void> {
    if (this.scanning || this.picking || !this.selectedTracks.length) return;
    if (chooseFolder) await this.chooseOutput();
    if (this.disposed || this.page !== 4) return;
    await this.organizer.preview(this.selectedTracks, this.settings.output, this.settings.outputKey);
  }

  archive(): void {
    const review = this.organizer;
    if (review.view !== 1 || review.busy || !review.ready.length || !this.settings.output ||
      review.output !== this.settings.output || review.key !== this.settings.outputKey || this.picking) return;
    this.queue.archive(review.ready);
    this.go(1, true);
  }

  convert(): void {
    if (!this.settings.output || !this.toConvert.length) return;
    this.queue.enqueue(this.toConvert, this.settings.profile);
    this.go(1, true);
  }

  draft(index: number, value: string): void {
    this.touched[index] = true;
    this.revision++;
    const updated = this.drafts.slice();
    updated[index] = value;
    this.draftSaved = false;
    this.drafts = updated;
    this.preview = false;
  }

  async addPicture(uri?: string): Promise<void> {
    const track = this.focus;
    if (this.picking || !this.context || !track || !this.writable || track.info.covers || this.picture) return;
    this.picking = true;
    try {
      const files = uri ? [uri] : await choose(this.context, false, 'picture');
      if (!files.length) return;
      const picture = await pickPicture(files[0]);
      if (this.disposed || this.focus !== track) {
        await picture.preview.release();
        return;
      }
      this.revision++;
      this.picture = picture;
      this.preview = false;
      this.draftSaved = false;
    } catch (_) {
      this.notify('请选择 8 MiB 内、最多 2400 万像素的 PNG 或 JPEG');
    } finally {
      this.picking = false;
    }
  }

  async lyricsFile(): Promise<void> {
    if (this.picking || !this.context || !this.focus) return;
    this.picking = true;
    const active = this.focus;
    try {
      const result = await choose(this.context, false, 'lyrics');
      if (!result.length) return;
      const raw = await readSidecar(result[0]);
      const text = /\.ttml$/i.test(result[0]) ? ttml(raw) : raw;
      if (this.focus === active) {
        this.draft(8, text);
        this.notify('歌词已载入编辑稿，原文件未改动');
      }
    } catch (_) {
      this.notify('未能读取歌词，请选择 1 MiB 内的 UTF-8 LRC 或 TTML');
    } finally {
      this.picking = false;
    }
  }

  shiftLyrics(delta: number): void {
    const updated = shift(this.lyrics, delta);
    if (updated === this.lyrics) this.notify('未发现可调整的 LRC 时间戳');
    else this.draft(8, updated);
  }

  saveCopy(lyricsOnly: boolean): void {
    const track = this.focus;
    if (!this.settings.output || !track || !track.info.stamp) return;
    const edits = emptyEdits();
    if (lyricsOnly) {
      if (!this.lyrics) return;
      edits[8] = this.lyrics;
    } else {
      if (!this.writable || !this.changeCount || !this.preview) return;
      this.changes.forEach((i: number) => { edits[i] = this.drafts[i].trim(); });
    }
    this.queue.enqueue([track], lyricsOnly ? 'lrc' : 'tags', edits, lyricsOnly ? undefined : this.picture?.ref);
    this.preview = false;
    this.go(1, true);
  }

  discover(): void {
    this.links = [];
    this.linkError = '';
    if (!this.discovery.trim()) return;
    if (/https?:\/\//i.test(this.discovery)) {
      try {
        this.links = parseLinks(this.discovery);
      } catch (error) {
        this.linkError = (error as Error).message;
      }
    } else {
      this.query = this.discovery.trim();
      this.albumKey = '';
      this.format = '';
      this.byAlbum = false;
      this.go(4);
    }
  }
}
