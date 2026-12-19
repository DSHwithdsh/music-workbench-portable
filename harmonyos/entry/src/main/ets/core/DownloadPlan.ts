import { Reference, ServiceItem, canonical, matchesReference } from './Catalog';
import { emptyEdits, transcodeStem } from './Library';
import { preset } from './Profiles';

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

// One-way keys, content hashes and numeric duplicate suffixes only. Never store names,
// addresses, query text, pairing information or service identifiers in this index.
export interface DownloadProof {
  key: string;
  sha: string;
  suffix: number;
}

export function decodeProofs(raw: string): DownloadProof[] {
  const records: DownloadProof[] = [];
  if (raw.length > 7900) return records;
  for (const row of raw.split('\n')) {
    const m = /^([0-9a-f]{64}) ([0-9a-f]{64}) ([1-9]\d{0,3})$/.exec(row);
    if (m && Number(m[3]) <= 1000 && records.length < 56) {
      records.push({ key: m[1], sha: m[2], suffix: Number(m[3]) });
    }
  }
  return records;
}
export function encodeProofs(records: DownloadProof[]): string {
  return records.slice(0, 56).map((p: DownloadProof) => p.key + ' ' + p.sha + ' ' + p.suffix.toString()).join('\n');
}
