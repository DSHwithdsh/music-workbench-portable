import { Track, transcodeStem } from './Library';

export class ArchiveItem {
  track: Track;
  artist: string;
  album: string;
  stem: string;
  suffix: string;
  reason: string = '';

  constructor(track: Track) {
    this.track = track;
    this.artist = transcodeStem(track.albumArtist, '');
    this.album = transcodeStem(track.field(2) || '未知专辑', '');
    const n = track.field(4).split('/')[0].trim();
    const number = /^\d{1,8}$/.test(n) ? parseInt(n, 10).toString().padStart(2, '0') : '00';
    this.stem = transcodeStem(number + ' - ' + (track.field(0) || track.title || '未知曲目'), '');
    this.suffix = track.info.format === 'WavPack' ? 'wv' : track.tagSuffix;
    if (!track.info.stamp || !['wav', 'flac', 'm4a', 'mp3', 'wv', 'opus'].includes(this.suffix) ||
      !track.name.toLowerCase().endsWith('.' + this.suffix)) {
      this.reason = '无法安全核对源文件类型';
    }
  }

  get base(): string { return this.artist + '/' + this.album + '/' + this.stem; }
  get relative(): string { return this.base + '.' + this.suffix; }
}

export function archivePlan(tracks: Track[]): ArchiveItem[] {
  const entries = tracks.map((track: Track) => new ArchiveItem(track));
  const seen = new Map<string, ArchiveItem>();
  for (const entry of entries) {
    if (entry.reason) continue;
    const key = entry.base.normalize('NFC').toLowerCase();
    const previous = seen.get(key);
    if (previous) {
      entry.reason = '本批目标重名';
      previous.reason = entry.reason;
    } else {
      seen.set(key, entry);
    }
  }
  return entries;
}

export function sameSizes(tracks: Track[]): Track[] {
  const seen = new Set<number>();
  const sizes = new Set<number>();
  for (const track of tracks) {
    if (track.info.stamp && track.info.size > 0) {
      if (seen.has(track.info.size)) sizes.add(track.info.size);
      seen.add(track.info.size);
    }
  }
  return tracks.filter((track: Track) => !!track.info.stamp && sizes.has(track.info.size));
}

export class DuplicateSet {
  tracks: Track[];

  constructor(tracks: Track[]) {
    this.tracks = tracks;
  }
}

export function duplicateSets(tracks: Track[], sums: string[]): DuplicateSet[] {
  const byHash = new Map<string, Track[]>();
  tracks.forEach((track: Track, index: number) => {
    const sum = sums[index];
    if (!sum) return;
    const key = track.info.size.toString() + '/' + sum;
    const list: Track[] = byHash.get(key) ?? [];
    list.push(track);
    byHash.set(key, list);
  });
  const results: DuplicateSet[] = [];
  byHash.forEach((list: Track[]) => {
    if (list.length > 1) results.push(new DuplicateSet(list));
  });
  return results;
}
