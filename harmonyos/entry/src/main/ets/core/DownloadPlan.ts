import { RecordItem, Reference, ServiceItem, canonical, matchesReference } from './Catalog';
import { duration, emptyEdits, transcodeStem } from './Library';
import { preset } from './Profiles';

// The Windows 0.4.1 launcher defaults to artist_album. Do not accept
// path strings or legacy staging locations from a remote service.
export const DOWNLOAD_LAYOUTS: string[] = ['artist_album', 'flat_album', 'flat'];

// Keep catalogue durations local. A title, artist name or track number alone
// must never associate an independent file with an Apple song.
export function expectedDuration(item: ServiceItem, refs: Reference[], rows: RecordItem[]): number {
  let ms = item.durationMs ?? 0;
  if (!item.adamId || !refs.length) return ms;
  for (const row of rows) {
    if (row.ref.kind !== 'song' || !matchesReference(item, row.ref) || !row.durationMs) continue;
    if (refs.some((ref: Reference) => ref.country === row.ref.country && matchesReference(item, ref) &&
      (ref.kind === 'song' || (ref.kind === 'album' && ref.id === row.albumId) ||
        (ref.kind === 'artist' && ref.id === row.artistId)))) {
      ms = Math.max(ms, row.durationMs);
    }
  }
  return ms;
}

// Allow up to two seconds for metadata rounding, padding and trim differences.
// A genuine short work with its own matching duration remains valid.
export function checkTrackLength(actual: number, expected: number): void {
  if (!Number.isFinite(actual) || actual <= 0) throw new Error('无法核对音频时长');
  if (actual + 2000 < expected) {
    throw new Error('音频只有 ' + duration(actual) + '，曲目时长为 ' + duration(expected) +
      '。可能是片段，请检查音源或版本');
  }
}

export function storedLayout(raw: string, previous: boolean): string {
  return DOWNLOAD_LAYOUTS.includes(raw) ? raw : (previous ? 'flat' : 'artist_album');
}

export class DownloadLayout {
  readonly first: string;
  readonly second: string;
  readonly prefix: string;

  constructor(item: ServiceItem, layout: string) {
    if (!DOWNLOAD_LAYOUTS.includes(layout)) throw new Error('请选择下载目录层级');
    const artist = transcodeStem(item.albumArtist?.trim() || item.artist.trim() || '未知艺人', '');
    const album = transcodeStem(item.album.trim() || '未知专辑', '');
    this.first = layout === 'flat' ? '' : (layout === 'flat_album' ? transcodeStem(artist + ' - ' + album, '') : artist);
    this.second = layout === 'artist_album' ? album : '';
    this.prefix = (this.first ? this.first + '/' : '') + (this.second ? this.second + '/' : '');
  }
}

// Candidate matching follows the desktop preference for catalogue ID,
// then a nonempty pair of artist and title. Only verified bytes can skip a job.
function normalized(text: string): string {
  return text.normalize('NFKC').trim().toLowerCase().replace(/ß/g, 'ss').replace(/ς/g, 'σ').replace(/\s+/g, ' ');
}
export function candidateRank(item: ServiceItem, id: string, artist: string, title: string): number {
  if (item.adamId && id === item.adamId) return 2;
  const requestedArtist = normalized(item.artist);
  const requestedTitle = normalized(item.title);
  return requestedArtist && requestedTitle && requestedArtist === normalized(artist) &&
    requestedTitle === normalized(title) ? 1 : 0;
}

export class ExportPlan {
  readonly id: string;
  readonly mode: string;
  readonly rate: number;
  readonly bits: number;
  readonly ext: string;
  readonly stem: string;

  constructor(item: ServiceItem, id: string) {
    if (id !== 'original' && preset(id).id !== id) throw new Error('请选择可用的输出格式');
    const source = item.format;
    const encoded = id !== 'original' && !!preset(id).capability;
    const target = id === 'original' ? source : id.split('_')[0].toUpperCase();
    this.mode = id === 'original' || (!encoded && target === source) ? 'receive' : id;
    if (this.mode !== 'receive' && ['MP3', 'AAC'].includes(source)) {
      throw new Error('AAC、MP3 目前只能保留原文件');
    }
    this.id = id;
    this.ext = target === 'ALAC' || target === 'AAC' ? '.m4a' : '.' + target.toLowerCase();
    this.stem = transcodeStem(item.title, '');
    // Use a supported encoder rate for high-resolution lossless input.
    this.bits = encoded ? 16 : 0;
    this.rate = encoded ? (item.sampleRate === 48000 ? 48000 : 44100) : 0;
  }

  name(suffix: number): string {
    if (!Number.isInteger(suffix) || suffix < 1 || suffix > 1000) throw new Error('文件序号不正确');
    return this.stem + (suffix === 1 ? '' : ' (' + suffix.toString() + ')') + this.ext;
  }
}

export function downloadFields(file: ServiceItem): string[] {
  const tags = emptyEdits();
  tags[0] = file.title;
  tags[1] = file.artist;
  tags[2] = file.album;
  tags[3] = file.albumArtist ?? '';
  if (file.track > 0) tags[4] = file.track.toString();
  if (file.disc > 0) tags[5] = file.disc.toString();
  return tags;
}

export function plans(file: ServiceItem, ids: string[]): ExportPlan[] {
  const result: ExportPlan[] = [];
  for (const id of ids) {
    const choice = new ExportPlan(file, id);
    if (!result.some((p: ExportPlan) => p.mode === choice.mode)) result.push(choice);
  }
  if (!result.length) throw new Error('请选择至少一种输出格式');
  return result;
}

// Multiple codecs and bit rates may use the same extension. Existing files in the
// chosen directory can still change the final suffix when the job runs.
export function previewNames(file: ServiceItem, ids: string[]): string[] {
  const seen: Map<string, number> = new Map<string, number>();
  return plans(file, ids).map((choice: ExportPlan) => {
    const number = (seen.get(choice.ext) ?? 0) + 1;
    seen.set(choice.ext, number);
    return choice.name(number);
  });
}

// Preserve the user's link order. Inside an album, disc precedes track number.
// The same song can appear in several links or in several source qualities.
export function trackOrder(items: ServiceItem[], refs: Reference[]): ServiceItem[] {
  if (!refs.length) return items.slice();
  const ordered: ServiceItem[] = [];
  const seen = new Set<string>();
  for (const ref of refs) {
    const group = items.filter((item: ServiceItem) => matchesReference(item, ref));
    if (ref.kind === 'album') group.sort((a: ServiceItem, b: ServiceItem) => a.disc - b.disc || a.track - b.track);
    for (const item of group) {
      if (seen.has(item.asset_id)) continue;
      ordered.push(item);
      seen.add(item.asset_id);
    }
  }
  return ordered;
}

export function defaultChoice(items: ServiceItem[]): string[] {
  const ids: string[] = [];
  const bySong = new Set<string>();
  for (const item of items) {
    if (item.adamId) {
      const key = canonical({ country: item.country, kind: 'song', id: item.adamId });
      if (bySong.has(key)) continue;
      bySong.add(key);
    }
    ids.push(item.asset_id);
  }
  return ids;
}

// One-way keys, content hashes and numeric sizes and suffixes only. Never store names,
// addresses, query text, pairing information or service identifiers in this index.
export interface DownloadProof {
  key: string;
  sha: string;
  suffix: number;
  bytes?: number;
}

export function decodeProofs(raw: string): DownloadProof[] {
  const records: DownloadProof[] = [];
  if (raw.length > 7900) return records;
  for (const row of raw.split('\n')) {
    const m = /^([0-9a-f]{64}) ([0-9a-f]{64}) ([1-9]\d{0,3})(?: ([1-9]\d{1,10}))?$/.exec(row);
    if (m && Number(m[3]) <= 1000 && records.length < 56) {
      const entry: DownloadProof = { key: m[1], sha: m[2], suffix: Number(m[3]) };
      if (m[4]) {
        const bytes = Number(m[4]);
        if (bytes < 44 || bytes > 16 * 1024 * 1024 * 1024) continue;
        entry.bytes = bytes;
      }
      records.push(entry);
    }
  }
  return records;
}
export function encodeProofs(records: DownloadProof[]): string {
  let text = '';
  for (const p of records.slice(0, 56)) {
    const line = p.key + ' ' + p.sha + ' ' + p.suffix.toString() + (p.bytes !== undefined ? ' ' + p.bytes.toString() : '');
    if (text.length + line.length + 1 > 7900) break;
    text += (text ? '\n' : '') + line;
  }
  return text;
}
