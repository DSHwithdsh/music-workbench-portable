import { util } from '@kit.ArkTS';
import { Https, Reply } from 'entry/ets/adapters/Https';
import { httpsBase } from 'entry/ets/core/Origin';
import { checkServer, endpoint, Folder, folders, PAGE_LENGTH, parseReply, Playlist, playlists, postData,
  Result, Song, song, songs, validKey } from './NavProtocol';
import { Login, saveLogin } from './NavSecrets';

export class NavClient {
  readonly base: string;
  version: string = '';
  libraries: Folder[] = [];
  private key: string;
  private active: boolean = false;
  private closed: boolean = false;
  private net: Https = new Https();

  constructor(login: Login) {
    this.base = httpsBase(login.base);
    if (!validKey(login.key)) throw new Error('请使用 Navidrome 生成的 API 密钥');
    this.key = login.key;
  }

  close(): void {
    this.closed = true;
    this.active = false;
    this.net.close();
    this.key = '';
    this.libraries = [];
  }

  private async call(op: string, args: Record<string, string> = {}): Promise<Result> {
    if (this.closed) throw new Error('已断开连接');
    const probe = op === 'getOpenSubsonicExtensions';
    if (!probe && !this.active) throw new Error('请先核对服务器');
    const fields: Record<string, string> = { 'Accept-Encoding': 'identity', 'Accept': 'application/json' };
    if (!probe) fields['Content-Type'] = 'application/x-www-form-urlencoded';
    const body = probe ? '' : postData(this.key, args);
    const url = this.base + endpoint(op);
    let result: Reply;
    try {
      result = await this.net.send(url, !probe, fields, body, 2 * 1024 * 1024);
    } catch (_) {
      throw new Error('无法读取服务器，请检查 HTTPS 连接和证书。单次响应应在 2 MiB 内。');
    }
    if (this.closed) throw new Error('已断开连接');
    if (result.status === 401 || result.status === 403 || result.status === 429) {
      throw new Error('登录失败或暂时受限，请检查密钥后再试');
    }
    if (result.status !== 200 || result.type.split(';')[0].trim().toLowerCase() !== 'application/json') {
      throw new Error('请填写 Navidrome 的 HTTPS 主页地址，包含服务器前缀');
    }
    return parseReply(util.TextDecoder.create('utf-8').decodeToString(new Uint8Array(result.body)));
  }

  async connect(): Promise<void> {
    checkServer(await this.call('getOpenSubsonicExtensions'), true);
    if (this.closed) throw new Error('已断开连接');
    this.active = true;
    this.version = checkServer(await this.call('ping'), false);
    this.libraries = folders(await this.call('getMusicFolders'));
  }

  async remember(): Promise<void> {
    if (!this.active || !this.libraries.length) throw new Error('请先连接服务器');
    await saveLogin({ base: this.base, key: this.key });
  }

  async search(folder: Folder, term: string, offset: number): Promise<Song[]> {
    const result = await this.call('search3', { 'musicFolderId': folder.id, 'query': term,
      'artistCount': '0', 'albumCount': '0', 'songCount': (PAGE_LENGTH + 1).toString(), 'songOffset': offset.toString() });
    return songs(result, 'tracks');
  }

  async favorites(folder: Folder): Promise<Song[]> {
    return songs(await this.call('getStarred2', { 'musicFolderId': folder.id }), 'favorites');
  }

  async lists(): Promise<Playlist[]> {
    return playlists(await this.call('getPlaylists'));
  }

  async members(list: Playlist): Promise<Song[]> {
    return songs(await this.call('getPlaylist', { 'id': list.id }), 'playlist', list.id);
  }

  private async read(id: string): Promise<Song> {
    const item = song((await this.call('getSong', { 'id': id })).song);
    if (item.id !== id) throw new Error('歌曲信息已变化，请刷新');
    return item;
  }

  async favorite(item: Song): Promise<Song> {
    await this.call(item.favorite ? 'unstar' : 'star', { 'id': item.id });
    const updated = await this.read(item.id);
    if (updated.favorite === item.favorite) throw new Error('收藏状态待确认，请刷新');
    return updated;
  }

  async rate(item: Song, value: number): Promise<Song> {
    if (!Number.isInteger(value) || value < 0 || value > 5) throw new Error('请选择 0 至 5 星');
    await this.call('setRating', { 'id': item.id, 'rating': value.toString() });
    const updated = await this.read(item.id);
    if (updated.rating !== value) throw new Error('评分待确认，请刷新');
    return updated;
  }

  async append(list: Playlist, item: Song): Promise<boolean> {
    const present = (await this.members(list)).some((row: Song) => row.id === item.id);
    if (present) return false;
    await this.call('updatePlaylist', { 'playlistId': list.id, 'songIdToAdd': item.id });
    if (!(await this.members(list)).some((row: Song) => row.id === item.id)) throw new Error('请刷新歌单确认结果');
    return true;
  }
}
