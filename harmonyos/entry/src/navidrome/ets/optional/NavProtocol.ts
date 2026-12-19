// Deliberately limited OpenSubsonic surface. No password login, media URL,
// arbitrary endpoint, bulk sync, background request or automated write retry.
export const PAGE_LENGTH: number = 12;
const operations: string[] = ['ping', 'getMusicFolders', 'search3', 'getPlaylists', 'getPlaylist',
  'getStarred2', 'getSong', 'star', 'unstar', 'setRating', 'updatePlaylist'];
const parameters: string[] = ['musicFolderId', 'query', 'songCount', 'songOffset', 'albumCount',
  'artistCount', 'id', 'rating', 'playlistId', 'songIdToAdd'];

export interface Folder { id: string; name: string; }
export interface Playlist extends Folder { count: number; }
export interface Song {
  id: string;
  title: string;
  artist: string;
  album: string;
  format: string;
  seconds: number;
  favorite: boolean;
  rating: number;
}

interface Feature { name: string; versions: number[]; }
interface Library { id: number | string; name: string; }
interface Collections { musicFolder?: Library[]; }
interface RawSong {
  id: string;
  title: string;
  artist?: string;
  album?: string;
  suffix?: string;
  duration?: number;
  starred?: string;
  userRating?: number;
}
interface Songs { song?: RawSong[]; }
interface RawPlaylist extends Folder { songCount: number; entry?: RawSong[]; }
interface Playlists { playlist?: RawPlaylist[]; }
interface Failure { code: number; }
export interface Result {
  status: string;
  type?: string;
  serverVersion?: string;
  openSubsonic?: boolean;
  openSubsonicExtensions?: Feature[];
  error?: Failure;
  musicFolders?: Collections;
  searchResult3?: Songs;
  playlists?: Playlists;
  playlist?: RawPlaylist;
  starred2?: Songs;
  song?: RawSong;
}

export function validKey(value: string): boolean {
  return typeof value === 'string' && /^nds_[A-Za-z0-9]{22}$/.test(value);
}

export function endpoint(operation: string): string {
  if (operation === 'getOpenSubsonicExtensions') return 'rest/getOpenSubsonicExtensions?f=json';
  if (!operations.includes(operation)) throw new Error('当前版本不支持这个操作');
  return 'rest/' + operation;
}

export function postData(key: string, args: Record<string, string>): string {
  if (!validKey(key)) throw new Error('请使用 Navidrome 生成的 API 密钥');
  let body = 'v=1.16.1&c=MusicWorkbench&f=json&apiKey=' + encodeURIComponent(key);
  for (const field of Object.keys(args)) {
    const value = args[field];
    if (!parameters.includes(field) || typeof value !== 'string' || value.length > 256 ||
      /[\u0000-\u001f\u007f]/.test(value)) throw new Error('请求信息无效');
    body += '&' + field + '=' + encodeURIComponent(value);
  }
  return body;
}

function readable(value: string | undefined): string {
  if (typeof value !== 'string') return '';
  return value.replace(/[\u0000-\u001f\u007f\u202a-\u202e\u2066-\u2069]/g, '').trim().slice(0, 220);
}

function id(value: string): string {
  if (typeof value !== 'string' || !/^[a-zA-Z0-9._:-]{1,180}$/.test(value)) {
    throw new Error('服务器返回了无效的编号');
  }
  return value;
}

export function parseReply(raw: string): Result {
  let result: Result;
  try {
    const envelope = JSON.parse(raw) as Record<string, Result>;
    result = envelope['subsonic-response'];
  } catch (_) {
    throw new Error('无法读取 Navidrome 响应，请检查服务器地址');
  }
  if (!result || (result.status !== 'ok' && result.status !== 'failed')) throw new Error('服务器响应格式不正确');
  if (result.status === 'ok' && !result.error) return result;
  const code = result.error?.code ?? 0;
  if (code === 50) throw new Error('当前账号没有此权限');
  if (code === 70) throw new Error('未找到歌曲或歌单，请刷新');
  if ([40, 41, 42, 43, 44].includes(code)) throw new Error('登录失败或暂时受限，请检查密钥后再试');
  throw new Error('Navidrome 未能完成操作');
}

export function checkServer(doc: Result, extensions: boolean): string {
  if (typeof doc.type !== 'string' || doc.type.toLowerCase() !== 'navidrome' || doc.openSubsonic !== true) {
    throw new Error('请输入支持 OpenSubsonic 的 Navidrome 服务器地址');
  }
  if (extensions) {
    const list = doc.openSubsonicExtensions;
    if (!Array.isArray(list) || !['formPost', 'apiKeyAuthentication'].every((name: string) =>
      list.some((item: Feature) => item?.name === name && Array.isArray(item.versions) && item.versions.includes(1)))) {
      throw new Error('服务器未提供 API 密钥和表单登录，已停止连接');
    }
  }
  return readable(doc.serverVersion).split(' ')[0];
}

export function folders(doc: Result): Folder[] {
  const rows = doc.musicFolders?.musicFolder;
  if (!Array.isArray(rows) || !rows.length) throw new Error('当前账号没有可访问的音乐库');
  const seen = new Set<string>();
  return rows.map((row: Library): Folder => {
    const key = typeof row?.id === 'number' && Number.isSafeInteger(row.id) ? row.id.toString() :
      typeof row?.id === 'string' ? row.id : '';
    const name = readable(row?.name);
    if (!/^\d{1,20}$/.test(key) || !name || seen.has(key)) throw new Error('音乐库信息不完整');
    seen.add(key);
    return { id: key, name: name };
  });
}

export function playlists(doc: Result): Playlist[] {
  if (!doc.playlists || Array.isArray(doc.playlists) || typeof doc.playlists !== 'object') {
    throw new Error('未收到完整的歌单列表');
  }
  const lists = doc.playlists.playlist ?? [];
  if (!Array.isArray(lists)) throw new Error('歌单列表无效');
  const seen = new Set<string>();
  return lists.map((entry: RawPlaylist): Playlist => {
    if (!entry || !readable(entry.name) || !Number.isSafeInteger(entry.songCount) || entry.songCount < 0) {
      throw new Error('歌单信息不完整');
    }
    const key = id(entry.id);
    if (seen.has(key)) throw new Error('歌单编号重复，请刷新');
    seen.add(key);
    return { id: key, name: readable(entry.name), count: entry.songCount };
  });
}

export function song(row?: RawSong): Song {
  if (!row || !readable(row.title)) throw new Error('歌曲信息不完整');
  const rating = row.userRating ?? 0;
  const seconds = row.duration ?? 0;
  return {
    id: id(row.id), title: readable(row.title), artist: readable(row.artist), album: readable(row.album),
    format: readable(row.suffix).toUpperCase().slice(0, 12), favorite: !!readable(row.starred),
    rating: Number.isInteger(rating) && rating >= 0 && rating <= 5 ? rating : 0,
    seconds: Number.isSafeInteger(seconds) && seconds > 0 && seconds <= 864000 ? seconds : 0
  };
}

export function songs(doc: Result, source: string, playlistId: string = ''): Song[] {
  let rows: RawSong[] = [];
  if (source === 'playlist') {
    const list = doc.playlist;
    if (!list || !playlistId || list.id !== playlistId || !Number.isSafeInteger(list.songCount) ||
      list.songCount !== (list.entry ?? []).length) throw new Error('歌单已变化，请刷新');
    rows = list.entry ?? [];
  } else {
    if (source !== 'tracks' && source !== 'favorites') throw new Error('未知的曲目列表');
    const group = source === 'tracks' ? doc.searchResult3 : doc.starred2;
    if (!group || typeof group !== 'object' || Array.isArray(group)) throw new Error('未收到曲目列表');
    rows = group.song ?? [];
  }
  if (!Array.isArray(rows) || (source === 'tracks' && rows.length > PAGE_LENGTH + 1)) {
    throw new Error('服务器返回的歌曲数量不正确');
  }
  return rows.map((entry: RawSong): Song => song(entry));
}
