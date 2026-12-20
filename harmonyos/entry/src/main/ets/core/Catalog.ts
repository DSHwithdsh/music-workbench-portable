import { MusicLink, parseLinks } from './Library';

export const STORES: string[] = ['us', 'cn', 'hk', 'tw', 'jp', 'gb', 'kr', 'ca', 'au', 'de', 'fr', 'sg'];
export const CATEGORIES: string[] = ['综合', '歌曲', '专辑', '艺人'];
export const EXPORT_TYPES: string[] = ['FLAC', 'ALAC', 'WAV', 'AAC', 'MP3'];
export const BLOCK_SIZE: number = 262144;
export const MAX_AUDIO: number = 8 * 1024 * 1024 * 1024;

export interface Reference {
  kind: string;
  country: string;
  id: string;
}

export function kindLabel(kind: string): string {
  return kind === 'album' ? '专辑' : kind === 'artist' ? '艺人' : kind === 'song' ? '歌曲' : '歌单';
}

export function numberId(value?: number): string {
  return value && Number.isSafeInteger(value) && value > 0 ? value.toString() : '';
}

export function reference(link: MusicLink): Reference {
  const kind = link.kind === '专辑' ? 'album' : link.kind === '歌曲' ? 'song' : link.kind === '艺人' ? 'artist' : 'playlist';
  if (!/^[a-z]{2}$/.test(link.country) ||
    !(kind === 'playlist' ? /^pl\.[a-zA-Z0-9-]{1,100}$/.test(link.identifier) : /^\d{1,20}$/.test(link.identifier))) {
    throw new Error('链接编号或地区不正确');
  }
  return { kind: kind, country: link.country, id: link.identifier };
}

// Requests never include the original URL, free-form query parameters or fragments.
export function references(text: string): Reference[] {
  const links = parseLinks(text);
  if (links.length > 50) throw new Error('一次最多处理 50 条不同的链接');
  return links.map((l: MusicLink) => reference(l));
}

export function shareURL(r: Reference): string {
  return 'https://music.apple.com/' + r.country + '/' + r.kind + '/id/' + r.id;
}

export function canonical(r: Reference): string {
  return r.country + '/' + r.kind + '/' + r.id;
}

export function appendDraft(previous: string, refs: Reference[]): string {
  const seen = new Set<string>();
  for (const word of previous.trim().split(/\s+/)) {
    try {
      for (const r of references(word)) seen.add(canonical(r));
    } catch (_) {
      // As in Windows 0.4.1, a half-written draft must not be discarded or submitted.
    }
  }
  const extra: string[] = [];
  for (const ref of refs) {
    if (!seen.has(canonical(ref))) {
      seen.add(canonical(ref));
      extra.push(shareURL(ref));
    }
  }
  if (!extra.length) return previous;
  const next = previous + (previous && !previous.endsWith('\n') ? '\n' : '') + extra.join('\n');
  if (next.length > 16384) throw new Error('链接草稿过长，请先清理已使用的链接');
  return next;
}

interface StoreRow {
  wrapperType?: string;
  kind?: string;
  artistId?: number;
  artistName?: string;
  trackName?: string;
  trackId?: number;
  trackTimeMillis?: number;
  trackNumber?: number;
  discNumber?: number;
  collectionName?: string;
  collectionId?: number;
  trackCount?: number;
  releaseDate?: string;
  artworkUrl100?: string;
  primaryGenreName?: string;
}
interface StoreResponse { results: StoreRow[]; }

export function label(value: string | undefined): string {
  if (typeof value !== 'string') return '';
  return value.replace(/[\x00-\x1f\x7f\u202a-\u202e\u2066-\u2069]/g, '').trim().slice(0, 220);
}
export function coverURL(raw: string | undefined): string {
  return raw && raw.length <= 1200 && /^https:\/\/is\d+(?:-ssl)?\.mzstatic\.com\/image\/[a-zA-Z0-9_\-./%]+$/.test(raw) ? raw : '';
}

export class RecordItem {
  ref: Reference;
  title: string;
  artist: string;
  album: string;
  albumId: string;
  artistId: string;
  cover: string;
  genre: string;
  year: string;
  durationMs: number;
  number: number;
  disc: number;
  count: number;

  constructor(row: StoreRow, ref: Reference) {
    this.ref = ref;
    this.artist = label(row.artistName);
    this.album = label(row.collectionName);
    this.albumId = numberId(row.collectionId);
    this.artistId = numberId(row.artistId);
    this.title = ref.kind === 'song' ? label(row.trackName) : ref.kind === 'album' ? this.album : this.artist;
    this.cover = coverURL(row.artworkUrl100);
    this.genre = label(row.primaryGenreName);
    this.year = /^\d{4}-/.test(row.releaseDate ?? '') ? (row.releaseDate ?? '').slice(0, 4) : '';
    this.durationMs = Number(numberId(row.trackTimeMillis));
    this.number = Number(numberId(row.trackNumber));
    this.disc = Number(numberId(row.discNumber));
    this.count = Number(numberId(row.trackCount));
  }

  albumRef(): Reference {
    return { kind: 'album', country: this.ref.country, id: this.albumId };
  }
}

export function storeRows(raw: string, country: string): RecordItem[] {
  const payload = JSON.parse(raw) as StoreResponse;
  if (!payload || !Array.isArray(payload.results) || payload.results.length > 512) {
    throw new Error('Apple 目录返回内容不完整');
  }
  const rows: RecordItem[] = [];
  const seen = new Set<string>();
  for (const row of payload.results) {
    if (!row || typeof row !== 'object') continue;
    let kind = '';
    let id = '';
    if (row.kind === 'song') {
      kind = 'song';
      id = numberId(row.trackId);
    } else if (row.wrapperType === 'collection') {
      kind = 'album';
      id = numberId(row.collectionId);
    } else if (row.wrapperType === 'artist') {
      kind = 'artist';
      id = numberId(row.artistId);
    }
    if (!id || seen.has(kind + id)) continue;
    const item = new RecordItem(row, { kind: kind, country: country, id: id });
    if (item.title) {
      rows.push(item);
      seen.add(kind + id);
    }
  }
  return rows;
}

export function albumSongs(rows: RecordItem[], album: Reference): RecordItem[] {
  return rows.filter((r: RecordItem) => r.ref.kind === 'song' && r.albumId === album.id &&
    r.ref.country === album.country).sort((a: RecordItem, b: RecordItem) => a.disc - b.disc || a.number - b.number);
}

export function catalogueURL(term: string, country: string, category: number, ref?: Reference): string {
  if (!/^[a-z]{2}$/.test(country)) throw new Error('请选择商店地区');
  const root = 'https://itunes.apple.com/';
  if (ref) {
    if (country !== ref.country || !/^\d{1,20}$/.test(ref.id) ||
      !['album', 'artist', 'song'].includes(ref.kind)) throw new Error('请到下载页查询这个歌单');
    return root + 'lookup?id=' + ref.id + '&country=' + country + '&entity=' +
      (ref.kind === 'artist' ? 'album' : 'song') + '&limit=200';
  }
  if (!term.trim() || term.length > 160 || !Number.isInteger(category) || category < 0 || category > 3) {
    throw new Error('请输入不超过 160 个字符的歌名、专辑或艺人');
  }
  const entity = ['', 'song', 'album', 'musicArtist'][category];
  return root + 'search?term=' + encodeURIComponent(term.trim()) + '&country=' + country +
    '&media=music' + (entity ? '&entity=' + entity : '') + '&limit=50';
}

export interface ServiceItem {
  albumArtist?: string;
  durationMs?: number;
  asset_id: string;
  title: string;
  artist: string;
  album: string;
  adamId: string;
  collectionId: string;
  artistId: string;
  playlistId: string;
  country: string;
  format: string;
  sampleRate: number;
  bitDepth: number;
  bytes: number;
  disc: number;
  track: number;
}

interface Availability { counts: number[]; }

export function availabilityCounts(raw: string, length: number): number[] {
  const page = JSON.parse(raw) as Availability;
  if (!page || !Array.isArray(page.counts) || length < 1 || length > 50 || page.counts.length !== length ||
    page.counts.some((n: number) => !Number.isInteger(n) || n < 0 || n > 10000)) {
    throw new Error('下载服务没有返回完整的检索结果');
  }
  return page.counts;
}

export interface ServicePage {
  items: ServiceItem[];
  total: number;
  offset: number;
  unmatched: number;
}

export function matchesReference(item: ServiceItem, link: Reference): boolean {
  if (item.country && link.country !== item.country) return false;
  const actual = link.kind === 'song' ? item.adamId : link.kind === 'album' ? item.collectionId :
    link.kind === 'artist' ? item.artistId : item.playlistId;
  return actual === link.id;
}

export function validExpectedDuration(value?: number): boolean {
  return value === undefined || (Number.isSafeInteger(value) && value >= 0);
}

function validField(text: string, pattern: RegExp): boolean {
  return typeof text === 'string' && (!text || pattern.test(text));
}

export function checkSong(a: ServiceItem, seen: Set<string>, refs: Reference[]): void {
  if (!a || typeof a.asset_id !== 'string' || !/^[0-9a-f]{32}$/.test(a.asset_id) || seen.has(a.asset_id) ||
    !Number.isInteger(a.bytes) || a.bytes < 44 || a.bytes > MAX_AUDIO || !EXPORT_TYPES.includes(a.format) ||
    (a.albumArtist !== undefined && typeof a.albumArtist !== 'string') ||
    !label(a.title) || typeof a.artist !== 'string' || typeof a.album !== 'string' ||
    !Number.isInteger(a.disc) || a.disc < 0 || a.disc > 9999 ||
    !Number.isInteger(a.track) || a.track < 0 || a.track > 99999 ||
    !validField(a.adamId, /^\d{1,20}$/) || !validField(a.collectionId, /^\d{1,20}$/) ||
    !validField(a.artistId, /^\d{1,20}$/) || !validField(a.playlistId, /^pl\.[a-zA-Z0-9-]{1,100}$/) ||
    !validField(a.country, /^[a-z]{2}$/) || !Number.isInteger(a.sampleRate) || a.sampleRate < 0 || a.sampleRate > 768000 ||
    !Number.isInteger(a.bitDepth) || a.bitDepth < 0 || a.bitDepth > 64 || !validExpectedDuration(a.durationMs) ||
    (refs.length && !refs.some((ref: Reference) => matchesReference(a, ref)))) throw new Error('服务曲目与请求不符');
  a.title = label(a.title);
  a.artist = label(a.artist);
  a.album = label(a.album);
  if (a.albumArtist !== undefined) a.albumArtist = label(a.albumArtist);
}

export function servicePage(raw: string, offset: number, refs: Reference[]): ServicePage {
  const data = JSON.parse(raw) as ServicePage;
  if (!data || !Array.isArray(data.items) || data.items.length > 50 || !Number.isInteger(data.total) ||
    data.total < 0 || data.total > 10000 || !Number.isInteger(offset) || offset < 0 || data.offset !== offset || data.total < data.offset + data.items.length ||
    !Number.isInteger(data.unmatched) || data.unmatched < 0 || data.unmatched > refs.length ||
    (data.total > offset && !data.items.length)) throw new Error('服务返回的曲目列表不完整');
  const seen = new Set<string>();
  for (const a of data.items) {
    checkSong(a, seen, refs);
    seen.add(a.asset_id);
  }
  return data;
}

export function privateHost(host: string): boolean {
  if (typeof host !== 'string' || !/^\d{1,3}(?:\.\d{1,3}){3}$/.test(host)) return false;
  const nums = host.split('.').map((v: string) => Number(v));
  if (nums.join('.') !== host || nums.some((v: number) => v > 255)) return false;
  return host === '127.0.0.1' || nums[0] === 10 || (nums[0] === 192 && nums[1] === 168) ||
    (nums[0] === 172 && nums[1] >= 16 && nums[1] <= 31);
}

export function serviceQuality(item: ServiceItem): string {
  return item.format + (item.bitDepth ? ' · ' + item.bitDepth.toString() + ' bit' : '') +
    (item.sampleRate ? ' · ' + (item.sampleRate / 1000).toString() + ' kHz' : '');
}
