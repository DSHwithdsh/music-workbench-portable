import { common } from '@kit.AbilityKit';
import { preferences } from '@kit.ArkData';
import { NavClient } from './NavClient';
import { Folder, PAGE_LENGTH, Playlist, Song } from './NavProtocol';
import { forgetLogin, hasSaved, Login, readLogin, supportsVault } from './NavSecrets';

function message(error: Error): string {
  // Never display transport diagnostics, raw response text or credentials.
  const text = error.message ?? '';
  return /^[\u3400-\u9fff]/.test(text) ? text : '未能完成操作，请检查服务器后重试';
}

@ObservedV2
export class NavSession {
  @Trace enabled: boolean = false;
  @Trace busy: boolean = false;
  @Trace connected: boolean = false;
  @Trace saved: boolean = false;
  @Trace mutable: boolean = false;
  @Trace server: string = '';
  @Trace notice: string = '';
  @Trace failure: boolean = false;
  @Trace folders: Folder[] = [];
  @Trace folder: number = 0;
  @Trace term: string = '';
  private current: string = '';
  @Trace tab: string = 'tracks';
  @Trace activeList?: Playlist;
  @Trace playlists: Playlist[] = [];
  @Trace page: number = 0;
  @Trace more: boolean = false;
  @Trace rows: Song[] = [];
  @Trace listPage: Playlist[] = [];
  @Trace revision: number = 0;
  @Trace picking?: Song;
  private store?: preferences.Preferences;
  private client?: NavClient;
  private epoch: number = 0;
  private closed: boolean = false;
  readonly vault: boolean = supportsVault();

  open(context: common.UIAbilityContext): void {
    this.closed = false;
    try {
      this.store = preferences.getPreferencesSync(context, { name: 'music_workbench_navidrome' });
      this.enabled = this.store.getSync('enabled', false) === true;
    } catch (_) {
      this.notice = '本次启用状态将不会保留';
    }
    if (this.enabled) this.checkSaved();
  }

  private async checkSaved(): Promise<void> {
    if (this.closed || !this.enabled) return;
    const id = this.epoch;
    try {
      const found = await hasSaved();
      if (id === this.epoch) this.saved = found;
    } catch (_) {
      if (id === this.epoch) this.status('暂时无法检查已保存的连接', true);
    }
  }

  toggle(enabled: boolean): void {
    this.enabled = enabled;
    if (!enabled) this.disconnect();
    if (enabled) this.checkSaved();
    try {
      if (!this.store) throw new Error('未能保留启用状态');
      this.store.putSync('enabled', enabled);
      this.store.flushSync();
    } catch (_) {
      this.status('未能保留启用状态', true);
    }
  }

  disconnect(): void {
    ++this.epoch;
    this.client?.close();
    this.client = undefined;
    this.connected = false;
    this.mutable = false;
    this.busy = false;
    this.server = '';
    this.folders = [];
    this.folder = 0;
    this.term = '';
    this.current = '';
    this.rows = [];
    this.playlists = [];
    this.listPage = [];
    this.activeList = undefined;
    this.picking = undefined;
    this.tab = 'tracks';
    this.page = 0;
    this.more = false;
    this.status('');
    this.checkSaved();
  }

  close(): void {
    this.closed = true;
    this.disconnect();
  }

  private status(text: string, failed: boolean = false): void {
    this.notice = text;
    this.failure = failed;
  }

  private async run(action: (id: number) => Promise<void>, mutation: boolean = false): Promise<void> {
    if (this.closed || this.busy || !this.enabled || (mutation && !this.mutable)) return;
    this.busy = true;
    this.status('');
    const id = ++this.epoch;
    try {
      await action(id);
    } catch (error) {
      if (id === this.epoch) {
        if (mutation) {
          // A Select can change visually before the server accepts the edit.
          this.revision++;
          this.rows = this.rows.slice();
        }
        this.status(message(error as Error) + (mutation ? '。请刷新核对结果，应用不会自动重试。' : ''), true);
      }
    } finally {
      if (id === this.epoch) this.busy = false;
    }
  }

  async connect(input?: Login): Promise<void> {
    if (this.connected) return;
    await this.run(async (id: number) => {
      const login = input ?? await readLogin();
      if (this.epoch !== id) return;
      const client = new NavClient(login);
      this.client = client;
      try {
        await client.connect();
      } catch (error) {
        client.close();
        if (this.client === client) this.client = undefined;
        throw error as Error;
      }
      if (this.epoch !== id || this.client !== client) return;
      this.folders = client.libraries.slice();
      this.server = 'Navidrome ' + client.version + ' · ' + client.base;
      this.connected = true;
      await this.load(client, id, 'tracks', 0);
    });
  }

  async save(): Promise<void> {
    const client = this.client;
    if (!client || !this.connected || this.saved) return;
    await this.run(async (id: number) => {
      await client.remember();
      if (id !== this.epoch) { this.checkSaved(); return; }
      this.saved = true;
      this.status('已保存到本机，下次需手动连接');
    });
  }

  async forget(): Promise<void> {
    if (this.connected || !this.saved) return;
    await this.run(async (id: number) => {
      await forgetLogin();
      if (id !== this.epoch) { this.checkSaved(); return; }
      this.saved = false;
      this.status('已从本机移除，服务器上的密钥不变');
    });
  }

  private async load(client: NavClient, id: number, tab: string, page: number,
    list?: Playlist, paging: boolean = false): Promise<void> {
    let items: Song[] = [];
    let lists: Playlist[] = [];
    const offset = page * PAGE_LENGTH;
    const term = paging ? this.current : this.term.trim();
    if (tab === 'tracks') items = await client.search(this.folders[this.folder], term, offset);
    else if (tab === 'favorites') items = await client.favorites(this.folders[this.folder]);
    else if (tab === 'playlist' && list) items = await client.members(list);
    else if (tab === 'lists') lists = await client.lists();
    else throw new Error('请选择歌单');
    if (this.epoch !== id) return;
    const total = tab === 'lists' ? lists.length : items.length;
    if (tab !== 'tracks') page = Math.min(page, Math.max(0, Math.ceil(total / PAGE_LENGTH) - 1));
    const start = tab === 'tracks' ? 0 : page * PAGE_LENGTH;
    this.more = total > start + PAGE_LENGTH;
    this.playlists = lists;
    this.rows = items.slice(start, start + PAGE_LENGTH);
    this.listPage = lists.slice(start, start + PAGE_LENGTH);
    this.page = page;
    this.activeList = list;
    this.picking = undefined;
    this.tab = tab;
    if (tab === 'tracks') {
      this.current = term;
      this.term = term;
    }
    this.revision++;
    if (total <= start) this.status(page ? '没有更多结果' :
      tab === 'lists' ? '没有可见歌单' : tab === 'favorites' ? '当前音乐库还没有收藏' : '未找到歌曲');
  }

  async browse(tab: string, page: number = 0, list?: Playlist): Promise<void> {
    const client = this.client;
    if (!client || !this.connected || page < 0 || page > 10000) return;
    await this.run((id: number) => this.load(client, id, tab, page, list));
  }

  async turnPage(step: number): Promise<void> {
    const client = this.client;
    const page = this.page + step;
    if (!client || !this.connected || page < 0 || page > 10000 || (step > 0 && !this.more)) return;
    await this.run((id: number) => this.load(client, id, this.tab, page, this.activeList, true));
  }

  folderAt(index: number): void {
    if (this.busy || !this.folders[index] || index === this.folder) return;
    this.folder = index;
    this.rows = [];
    this.picking = undefined;
    this.listPage = [];
    this.more = false;
    this.page = 0;
    this.browse(this.tab === 'favorites' ? 'favorites' : 'tracks');
  }

  async change(item: Song, rating: number = -1): Promise<void> {
    const client = this.client;
    if (!client || !this.connected) return;
    await this.run(async (id: number) => {
      const row = rating === -1 ? await client.favorite(item) : await client.rate(item, rating);
      if (id !== this.epoch) return;
      if (this.tab === 'favorites' && !row.favorite) {
        this.rows = this.rows.filter((s: Song) => s.id !== row.id);
        // The item formerly at the start of the next page now belongs here.
        await this.load(client, id, 'favorites', this.page);
        if (id !== this.epoch) return;
      } else {
        this.revision++;
        this.rows = this.rows.map((s: Song) => s.id === row.id ? row : s);
      }
      this.status(rating === -1 ? (row.favorite ? '已收藏' : '已取消收藏') : (rating ? '评分已保存' : '已清除评分'));
    }, true);
  }

  async chooseList(item: Song): Promise<void> {
    const client = this.client;
    if (!client || !this.connected || !this.mutable) return;
    await this.run(async (id: number) => {
      const lists = await client.lists();
      if (id !== this.epoch) return;
      if (!lists.length) {
        this.status('请先在服务器上创建歌单');
        return;
      }
      this.playlists = lists;
      this.picking = item;
    });
  }

  async addToList(index: number): Promise<void> {
    const client = this.client;
    const item = this.picking;
    const list = this.playlists[index];
    if (!client || !this.connected || !item || !list) return;
    await this.run(async (id: number) => {
      const added = await client.append(list, item);
      if (id !== this.epoch) return;
      this.picking = undefined;
      this.status(added ? '已加入「' + list.name + '」' : '歌单中已有这首歌');
    }, true);
  }
}
