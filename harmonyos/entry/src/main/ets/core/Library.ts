// No HarmonyOS imports here. This file is also exercised by tests/rules.mjs.
export const FIELD_NAMES: string[] =
  ['歌曲名称', '艺术家', '专辑名称', '专辑艺术家', '曲目编号', '碟号', '年份', '流派', '内嵌歌词'];

export interface Details {
  stamp: string;
  format: string;
  adamId?: string;
  sampleRate: number;
  bits: number;
  channels: number;
  bitrate: number;
  durationMs: number;
  size: number;
  covers: number;
  fields: string[][];
}

export function emptyEdits(): string[] {
  return ['', '', '', '', '', '', '', '', ''];
}

export function audioName(name: string): boolean {
  return !name.startsWith('.') && /\.(wav|flac|m4a|mp4|mp3|opus|wv|aac)$/i.test(name);
}

function stem(name: string): string {
  const index = name.lastIndexOf('.');
  return index < 1 ? name : name.slice(0, index);
}

// macOS 0.4.1 music_organizer.transcode_name: UTF-8 byte budget as well as character budget.
export function transcodeStem(title: string, file: string): string {
  let text = title.trim();
  if (!text) {
    text = stem(file).trim().replace(/^(?:\d{1,3}\s*[-–—.)、_]\s*|0\d{1,2}\s+)(?=\S)/, '');
  }
  let result = '';
  let bytes = 0;
  let count = 0;
  for (let i = 0; i < text.length && count < 150; ++i) {
    const point = text.codePointAt(i) ?? 0;
    bytes += point < 0x80 ? 1 : (point < 0x800 ? 2 : (point < 0x10000 ? 3 : 4));
    if (bytes > 180) {
      break;
    }
    result += String.fromCodePoint(point);
    count++;
    if (point > 0xFFFF) {
      ++i;
    }
  }
  result = result.replace(/[<>:"/\\|?*\x00-\x1f]/g, '_').trim().replace(/[. ]+$/, '') || '_';
  if (result.startsWith('.') || /^(?:con|prn|aux|nul|conin\$|conout\$|(?:com|lpt)[1-9¹²³])(?:\.|$)/i.test(result)) {
    return transcodeStem('_' + result, '');
  }
  return result;
}

export function quality(info: Details): string {
  if (['WAV', 'FLAC', 'ALAC', 'WavPack'].includes(info.format)) {
    if (info.bits > 16 || info.sampleRate > 48000) {
      return 'Hi-Res Lossless';
    }
    return info.format === 'WAV' ? 'WAV' : 'Lossless';
  }
  return info.format;
}

export function two(value: number): string {
  return Math.floor(value).toString().padStart(2, '0');
}

export function duration(ms: number): string {
  const s = Math.max(0, Math.floor(ms / 1000));
  return (s >= 3600 ? Math.floor(s / 3600) + ':' + two((s / 60) % 60) : Math.floor(s / 60).toString())
    + ':' + two(s % 60);
}

export function fileSize(bytes: number): string {
  const unit = bytes > 1024 * 1024 ? 1048576 : 1024;
  return (bytes / unit).toFixed(1) + (unit === 1024 ? ' KiB' : ' MiB');
}

export class Track {
  temporary: boolean = false;
  libraryUri: string = '';
  libraryKey: string = '';
  uri: string;
  name: string;
  folder: string;
  info: Details;

  constructor(uri: string, name: string, folder: string, info: Details) {
    this.uri = uri;
    this.name = name;
    this.folder = folder;
    this.info = info;
  }

  field(index: number): string {
    return this.info.fields[index].join(' / ');
  }

  get title(): string { return this.field(0) || stem(this.name); }
  get artist(): string { return this.field(1) || '未知艺人'; }
  get album(): string { return this.field(2) || this.folder || '未知专辑'; }
  get albumArtist(): string { return this.field(3) || this.artist; }
  get albumKey(): string { return this.albumArtist + '\u0000' + this.album; }
  get canEdit(): boolean {
    return ['WAV', 'FLAC', 'ALAC', 'AAC', 'MP3'].includes(this.info.format);
  }
  get canSplit(): boolean {
    return !!this.info.stamp && (this.info.format === 'WAV' || this.info.format === 'FLAC');
  }
  get tagSuffix(): string {
    return ['ALAC', 'AAC'].includes(this.info.format) ? 'm4a' : this.info.format.toLowerCase();
  }
  get spec(): string {
    const rate = this.info.sampleRate > 0 ? (this.info.sampleRate / 1000).toString() + ' kHz' : '';
    const bits = this.info.bits ? this.info.bits + ' bit' : (this.info.bitrate ? this.info.bitrate + ' kbps' : '');
    return [this.info.format, rate, bits].filter((part: string) => part !== '').join(' · ');
  }

  number(index: number): number {
    const part = this.field(index).split('/')[0].trim();
    return /^\d+$/.test(part) ? Number(part) : 0;
  }
}

export function filterTracks(items: Track[], query: string, format: string = '', sort: number = 0): Track[] {
  const words = query.trim().toLowerCase().split(/\s+/);
  const result = items.filter((t: Track) => {
    if (format && t.info.format !== format) return false;
    const text = [t.title, t.artist, t.album, t.albumArtist, t.name].join(' ').toLowerCase();
    return words.every((word: string) => text.includes(word));
  });
  if (sort === 1) result.sort((a: Track, b: Track) => a.title.localeCompare(b.title));
  if (sort === 2) {
    result.sort((a: Track, b: Track) => a.albumArtist.localeCompare(b.albumArtist) ||
      a.album.localeCompare(b.album) || a.number(5) - b.number(5) || a.number(4) - b.number(4) ||
      a.title.localeCompare(b.title));
  }
  if (sort === 3) result.sort((a: Track, b: Track) => b.info.durationMs - a.info.durationMs);
  return result;
}

export class Album {
  key: string;
  name: string;
  artist: string;
  count: number = 1;

  constructor(track: Track) {
    this.key = track.albumKey;
    this.name = track.album;
    this.artist = track.albumArtist;
  }
}

export function albums(tracks: Track[]): Album[] {
  const index = new Map<string, Album>();
  const result: Album[] = [];
  tracks.forEach((t: Track) => {
    const group = index.get(t.albumKey);
    if (group) {
      group.count++;
    } else {
      const item = new Album(t);
      result.push(item);
      index.set(item.key, item);
    }
  });
  return result;
}

export class MusicLink {
  kind: string;
  country: string;
  identifier: string;

  constructor(kind: string, country: string, identifier: string) {
    this.kind = kind;
    this.country = country;
    this.identifier = identifier;
  }
}

// Decode only the share link structure. Never fetch, authorize, or forward query strings.
export function parseLinks(input: string): MusicLink[] {
  const text = input.replace(/\[[^\]]*\]\((https:\/\/music\.apple\.com\/[^\s)]+)\)/gi, '$1').trim();
  const links: MusicLink[] = [];
  const seen = new Set<string>();
  for (const part of text.split(/\s+/)) {
    const url = part.replace(/^[\uFEFF"'<>，,；;]+|["'<>，,；;。]+$/g, '');
    const match = /^https:\/\/music\.apple\.com\/([a-z]{2})\/(album|song|playlist|artist)\/(?:[^\/?#\\]+\/)?([a-z0-9.-]+)\/?(?:[?#][^\s\\]*)?$/i.exec(url);
    if (!match) throw new Error('请输入完整的 Apple Music 专辑、歌曲、艺人或歌单链接');
    const type = match[2].toLowerCase();
    const country = match[1].toLowerCase();
    const song = type === 'album' && /[?&]i=(\d+)(?:&|#|$)/.exec(url.split('#')[0]);
    const id = song && type === 'album' ? song[1] : match[3];
    if (type === 'playlist' ? !/^pl\.[a-z0-9-]+$/i.test(id) : !/^\d+$/.test(id)) {
      throw new Error('该链接缺少有效的资源编号');
    }
    const kind = type === 'playlist' ? '歌单' : type === 'artist' ? '艺人' :
      (type === 'song' || song ? '歌曲' : '专辑');
    const key = country + '/' + kind + '/' + id;
    if (!seen.has(key)) {
      links.push(new MusicLink(kind, country, id));
      seen.add(key);
    }
  }
  return links;
}

export function harmonyVersion(tag: string): string {
  const match = /^v((?:0|[1-9]\d*)\.(?:0|[1-9]\d*)\.(?:0|[1-9]\d*))\+harmonyos$/.exec(tag);
  return match ? match[1] : '';
}
