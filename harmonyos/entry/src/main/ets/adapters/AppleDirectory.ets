import { util } from '@kit.ArkTS';
import { http } from '@kit.NetworkKit';
import { deviceInfo } from '@kit.BasicServicesKit';
import { RecordItem, Reference, albumSongs, catalogueURL, canonical, storeRows } from '../core/Catalog';

class DirectoryView {
  rows: RecordItem[];
  focus?: RecordItem;
  parent?: RecordItem;
  country: string;
  selected: string[];
  summary: string;
  constructor(country: string, rows: RecordItem[], parent: RecordItem | undefined, summary: string) {
    this.rows = rows;
    this.parent = parent;
    this.country = country;
    this.focus = rows[0];
    this.selected = [];
    this.summary = summary;
  }
}

// Public metadata only. A request starts exclusively on explicit search or drill-down.
// Never send the contents of a link editor, a local filename, or a service token to Apple.
@ObservedV2
export class AppleDirectory {
  @Trace query: string = '';
  @Trace category: number = 0;
  @Trace busy: boolean = false;
  @Trace message: string = '';
  @Trace error: boolean = false;
  @Trace rows: RecordItem[] = [];
  @Trace selected: string[] = [];
  @Trace focus?: RecordItem;
  @Trace parent?: RecordItem;
  @Trace canReturn: boolean = false;
  @Trace searched: boolean = false;
  @Trace filtered: boolean = false;
  @Trace checking: boolean = false;
  @Trace private matches: string[] = [];
  private filterRequest: number = 0;

  @Computed get visible(): RecordItem[] {
    return this.filtered ? this.rows.filter((r: RecordItem) => this.matches.includes(canonical(r.ref))) : this.rows;
  }

  unfilter(): void {
    ++this.filterRequest;
    this.checking = false;
    this.filtered = false;
    this.matches = [];
    if (!this.focus && this.rows.length) this.focus = this.rows[0];
  }

  async filter(query: (refs: Reference[], current: () => boolean) => Promise<string[]>): Promise<void> {
    if (this.filtered || this.checking) {
      this.unfilter();
      return;
    }
    const ticket = ++this.filterRequest;
    this.checking = true;
    try {
      const hits = await query(this.rows.map((r: RecordItem) => r.ref), () => ticket === this.filterRequest);
      if (ticket !== this.filterRequest) return;
      this.matches = hits;
      this.filtered = true;
      const next = this.rows.filter((r: RecordItem) => hits.includes(canonical(r.ref)));
      this.selected = this.selected.filter((id: string) => next.some((r: RecordItem) =>
        r.ref.kind === 'song' && r.ref.id === id));
      this.focus = next[0] ?? this.parent;
    } finally {
      if (ticket === this.filterRequest) this.checking = false;
    }
  }
  private generation: number = 0;
  private active: http.HttpRequest[] = [];
  private history: DirectoryView[] = [];
  private country: string = 'us';

  @Computed get songs(): RecordItem[] {
    return this.visible.filter((r: RecordItem) => r.ref.kind === 'song');
  }

  @Computed get chosen(): Reference[] {
    return this.visible.filter((item: RecordItem) => item.ref.kind === 'song' && this.selected.includes(item.ref.id))
      .map((item: RecordItem) => item.ref);
  }

  toggle(item: RecordItem): void {
    this.focus = item;
    if (item.ref.kind !== 'song') return;
    this.selected = this.selected.includes(item.ref.id) ?
      this.selected.filter((s: string) => s !== item.ref.id) : this.selected.concat([item.ref.id]);
  }

  selectAll(): void {
    this.selected = this.selected.length === this.songs.length ? [] :
      this.songs.map((item: RecordItem) => item.ref.id);
  }

  private async read(url: string, country: string): Promise<RecordItem[]> {
    const req = http.createHttp();
    this.active.push(req);
    const options: http.HttpRequestOptions = {
      method: http.RequestMethod.GET, usingCache: false, connectTimeout: 6000, readTimeout: 12000,
      expectDataType: http.HttpDataType.ARRAY_BUFFER, maxLimit: 2 * 1024 * 1024
    };
    if (deviceInfo.sdkApiVersion >= 23) options.maxRedirects = 0;
    try {
      const response = await req.request(url, options);
      if (response.responseCode === 429 || response.responseCode === 403) throw new Error('目录暂时限制访问，请稍后再试');
      if (response.responseCode !== 200 || !(response.result instanceof ArrayBuffer)) {
        throw new Error('Apple 目录暂时不可用');
      }
      const raw = util.TextDecoder.create('utf-8').decodeToString(new Uint8Array(response.result as ArrayBuffer));
      return storeRows(raw, country);
    } catch (error) {
      if ((error as Error).message === '目录暂时限制访问，请稍后再试') throw error as Error;
      throw new Error('Apple 曲库暂时连不上，请检查网络或稍后再试');
    } finally {
      const i = this.active.indexOf(req);
      if (i !== -1) {
        this.active.splice(i, 1);
        req.destroy();
      }
    }
  }

  cancel(): void {
    this.unfilter();
    ++this.generation;
    const requests = this.active;
    this.active = [];
    for (const req of requests) req.destroy();
    this.busy = false;
  }

  reset(): void {
    this.cancel();
    this.parent = undefined;
    this.rows = [];
    this.selected = [];
    this.focus = undefined;
    this.history = [];
    this.canReturn = false;
    this.message = '';
    this.error = false;
    this.searched = false;
  }

  back(): void {
    this.cancel();
    const previous = this.history.pop();
    if (!previous) return;
    this.rows = previous.rows;
    this.focus = previous.focus;
    this.parent = previous.parent;
    this.message = previous.summary;
    this.country = previous.country;
    this.selected = previous.selected;
    this.error = false;
    this.canReturn = this.history.length > 0;
  }

  async search(store: string, ref?: Reference, drill: boolean = false): Promise<void> {
    const country = ref?.country ?? store;
    const term = this.query.trim();
    if (!ref && (!term || term.length > 160 || /https?:\/\//i.test(term))) {
      this.message = '请输入歌名、专辑或艺人，或先解析链接';
      this.error = true;
      return;
    }
    if (drill && this.rows.length) {
      const previous = new DirectoryView(this.country, this.rows, this.parent, this.message);
      previous.focus = this.focus;
      previous.selected = this.selected;
      this.history.push(previous);
      if (this.history.length > 8) this.history.shift();
      this.canReturn = true;
    } else {
      this.reset();
    }
    this.cancel();
    const generation = this.generation;
    const category = this.category;
    this.country = country;
    this.busy = true;
    this.searched = true;
    this.error = false;
    this.message = '正在查询 Apple 曲库…';
    this.focus = undefined;
    this.parent = undefined;
    this.rows = [];
    this.selected = [];
    try {
      let rows: RecordItem[] = [];
      if (!ref && category === 0) {
        let completed = 0;
        let limited = false;
        for (const part of [1, 2]) {
          try {
            const page = await this.read(catalogueURL(term, country, part), country);
            rows = rows.concat(page);
            completed++;
          } catch (error) {
            limited = limited || (error as Error).message === '目录暂时限制访问，请稍后再试';
            // A failed collection request must not hide a successful song search.
          }
          if (generation !== this.generation) return;
        }
        if (!completed || (completed !== 2 && !rows.length)) {
          throw new Error(limited ? '目录暂时限制访问，请稍后再试' : '无法查询目录');
        }
      } else {
        rows = await this.read(catalogueURL(term, country, category, ref), country);
      }
      if (generation !== this.generation) return;
      if (ref) {
        this.parent = rows.find((r: RecordItem) => canonical(r.ref) === canonical(ref));
        if (ref.kind === 'album') rows = albumSongs(rows, ref);
        if (ref.kind === 'artist') rows = rows.filter((r: RecordItem) => r.ref.kind === 'album' && r.artistId === ref.id);
        if (ref.kind === 'song') {
          rows = this.parent ? [this.parent] : [];
          this.parent = undefined;
        }
      }
      this.rows = rows;
      this.focus = rows[0] ?? this.parent;
      this.message = rows.length ? country.toUpperCase() + ' · ' + rows.length.toString() + ' 项' :
        '未找到结果，试试别的关键词或地区';
      if (this.parent?.ref.kind === 'album' && this.parent.count && this.parent.count !== rows.length) {
        this.message = '专辑共 ' + this.parent.count.toString() + ' 首，当前显示 ' + rows.length.toString() + ' 首';
      }
    } catch (error) {
      if (generation !== this.generation) return;
      this.error = true;
      this.message = (error as Error).message === '目录暂时限制访问，请稍后再试' ?
        '目录暂时限制访问，请稍后再试' : 'Apple 曲库暂时连不上，请检查网络或稍后再试';
    } finally {
      if (generation === this.generation) this.busy = false;
    }
  }
}
