import { audioName, emptyEdits, Track } from './Library';

export enum FileKind {
  Other, Audio, Lyric, Picture, Cue
}

export function fileKind(name: string): FileKind {
  if (audioName(name)) return FileKind.Audio;
  if (/\.(?:lrc|ttml)$/i.test(name)) return FileKind.Lyric;
  if (/\.(?:jpg|jpeg|png)$/i.test(name)) return FileKind.Picture;
  if (/\.cue$/i.test(name)) return FileKind.Cue;
  return FileKind.Other;
}

function base(name: string): string {
  return name.replace(/\.[^.]*$/, '').trim().normalize('NFC').toLowerCase();
}

function parent(uri: string): string {
  // Compare the entire granted parent including provider authority. Never construct a sibling URI.
  return uri.substring(0, uri.lastIndexOf('/'));
}

export class Attachment {
  uri: string;
  name: string;
  kind: FileKind;

  constructor(uri: string, name: string) {
    this.uri = uri;
    this.name = name;
    this.kind = fileKind(name);
  }
}

export class DropPlan {
  readonly page: number;
  approvedRevision: number = -1;
  readonly audio: string[] = [];
  readonly folders: string[] = [];
  readonly extras: Attachment[] = [];
  readonly cues: Attachment[] = [];
  skipped: number = 0;
  private seen: Set<string> = new Set();

  constructor(page: number) {
    this.page = page;
  }

  add(uri: string, name: string, folder: boolean = false, scanned: boolean = false): void {
    if (!uri.startsWith('file://') || this.seen.has(uri)) return;
    this.seen.add(uri);
    const item = new Attachment(uri, name);
    if (folder) this.folders.push(uri);
    else if (item.kind === FileKind.Audio) this.audio.push(uri);
    else if (this.page === 3 && (item.kind === FileKind.Lyric || item.kind === FileKind.Picture)) {
      this.extras.push(item);
    } else if (!scanned && this.page === 2 && item.kind === FileKind.Cue) this.cues.push(item);
    else if (!scanned) this.skipped++;
  }

  get hasMusic(): boolean { return this.audio.length + this.folders.length > 0; }
}

export class TrackMatch {
  track: Track;
  lyrics: Attachment[] = [];
  pictures: Attachment[] = [];
  manual: boolean = false;

  constructor(track: Track) { this.track = track; }

  get conflicts(): boolean { return this.lyrics.length > 1 || this.pictures.length > 1; }
}

// Like 0.4.1 match_lrc_folder, prefer local matches and never choose one of several candidates.
// A single separately dropped sidecar can also be offered to the current track for explicit review.
export class MatchSet {
  readonly rows: TrackMatch[] = [];
  readonly byUri: Map<string, TrackMatch> = new Map();
  unmatched: number = 0;

  constructor(tracks: Track[], extras: Attachment[], manual: boolean = false) {
    const byPath = new Map<string, TrackMatch[]>();
    const byName = new Map<string, TrackMatch[]>();
    for (const track of tracks) {
      if (this.byUri.has(track.uri)) continue;
      const row = new TrackMatch(track);
      this.rows.push(row);
      this.byUri.set(track.uri, row);
      const key = base(track.name);
      this.index(byName, key, row);
      this.index(byPath, parent(track.uri) + '\u0000' + key, row);
    }
    const exact = new Set<string>();
    const seen = new Set<string>();
    for (const item of extras) {
      if (item.kind !== FileKind.Lyric && item.kind !== FileKind.Picture) continue;
      if (seen.has(item.uri)) continue;
      seen.add(item.uri);
      const key = base(item.name);
      const near = byPath.get(parent(item.uri) + '\u0000' + key);
      const rows = near ?? byName.get(key);
      let row = rows?.length === 1 ? rows[0] : undefined;
      if (!row && !rows && manual && this.rows.length === 1 && extras.length === 1) {
        row = this.rows[0];
        row.manual = true;
      }
      if (!row) {
        this.unmatched++;
        continue;
      }
      const group = row.track.uri + '\u0000' + item.kind.toString();
      const candidates = item.kind === FileKind.Lyric ? row.lyrics : row.pictures;
      if (near && !exact.has(group)) {
        this.unmatched += candidates.length;
        candidates.length = 0;
        exact.add(group);
      }
      if (near || !exact.has(group)) candidates.push(item);
      else this.unmatched++;
    }
  }

  private index(map: Map<string, TrackMatch[]>, key: string, row: TrackMatch): void {
    const rows = map.get(key);
    if (rows) rows.push(row);
    else map.set(key, [row]);
  }
}

export class Suggestion {
  values: string[] = emptyEdits();
  sources: string[] = emptyEdits();
  notes: string[] = [];

  get count(): number { return this.values.filter((s: string) => s.length > 0).length; }
}

function exactText(text: string): string {
  return text.normalize('NFKC').toLowerCase().trim().replace(/\s+/g, ' ');
}

// Local suggestions only. No network request, fuzzy winner, guessed folder album or placeholder artist.
export function suggest(track: Track, tracks: Track[], drafts: string[], touched: boolean[],
  lyric: string, lyricName: string): Suggestion {
  const result = new Suggestion();
  const put = (slot: number, raw: string, source: string): void => {
    const value = raw.trim();
    if (!value || touched[slot] || drafts[slot]?.trim() || track.info.fields[slot].length ||
      result.values[slot] || (slot !== 8 && value.length > 1024)) return;
    result.values[slot] = value;
    result.sources[slot] = source;
  };
  if (lyric) {
    put(8, lyric, lyricName);
    if (!result.values[8]) result.notes.push('保留原有或手动编辑的歌词');
    const keys = ['ti', 'ar', 'al'];
    const headers: string[] = ['', '', ''];
    const ambiguous = new Set<number>();
    for (const line of lyric.split('\n')) {
      const tag = /^\s*\[(ti|ar|al):([^\]\r\n]+)\]\s*$/i.exec(line);
      if (!tag) continue;
      const index = keys.indexOf(tag[1].toLowerCase());
      if (headers[index] && headers[index] !== tag[2].trim()) ambiguous.add(index);
      headers[index] = tag[2].trim();
    }
    headers.forEach((value: string, slot: number) => {
      if (!ambiguous.has(slot)) put(slot, value, lyricName);
    });
    if (ambiguous.size) result.notes.push('歌词头包含冲突字段，已跳过冲突值');
  }
  const stem = track.name.replace(/\.[^.]+$/, '').trim();
  const number = /^(\d{1,3})\s*(?:[-._]\s*|\s+)(.+)$/.exec(stem);
  const rest = number ? number[2].trim() : stem;
  const pair = /^(.+?)\s+[-–—]\s+(.+)$/.exec(rest);
  if (pair) put(1, pair[1], '文件名');
  if (number && Number(number[1]) > 0) put(4, Number(number[1]).toString(), '文件名');
  put(0, pair ? pair[2] : rest, '文件名');
  // Prefer a single fully identified edition. Different artists, editions and ties need manual review.
  const key = (i: number): string => exactText(drafts[i] || track.field(i) || result.values[i]);
  const title = key(0);
  const artist = key(1);
  const album = key(2);
  if (title && artist && track.info.durationMs > 0) {
    const copies = tracks.filter((other: Track) => other.uri !== track.uri && other.info.durationMs > 0 &&
      Math.abs(track.info.durationMs - other.info.durationMs) <= 3000 &&
      exactText(other.field(0)) === title && exactText(other.field(1)) === artist &&
      (!album || exactText(other.field(2)) === album));
    if (copies.length === 1) {
      for (let i = 2; i < 8; ++i) {
        if (copies[0].info.fields[i].length === 1) put(i, copies[0].field(i), '音乐库 · ' + copies[0].name);
      }
    } else if (copies.length > 1) result.notes.push('音乐库内有多个版本，未采用其标签');
  }
  return result;
}
