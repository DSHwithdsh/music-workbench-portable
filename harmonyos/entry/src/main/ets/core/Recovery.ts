import { Track } from './Library';
import { DEPTHS, preset, RATES } from './Profiles';

// No path, filename, tags, cover, lyrics, account or raw error is recorded.
// The user must make each original accessible again and explicitly approve a new copy.
export interface Interrupted {
  stamp: string;
  libraryKey: string;
  destinationKey: string;
  profile: string;
  sampleRate: number;
  bitDepth: number;
  compression: number;
}

export class RecoveryRow {
  item: Interrupted;
  source?: Track;
  index: number;
  constructor(item: Interrupted, source: Track | undefined, index: number) {
    this.item = item;
    this.source = source;
    this.index = index;
  }
}

export function restoreJournal(text: string): Interrupted[] {
  if (text.length > 8 * 1024 * 1024) return [];
  const result: Interrupted[] = [];
  try {
    const rows = JSON.parse(text) as Interrupted[];
    if (!Array.isArray(rows)) return result;
    for (const row of rows) {
      if (!row || typeof row.stamp !== 'string' || !/^\d+\/\d+\/\d+\/-?\d+\/\d+$/.test(row.stamp) ||
        typeof row.libraryKey !== 'string' || (row.libraryKey && !/^\d+\/\d+$/.test(row.libraryKey)) ||
        typeof row.destinationKey !== 'string' || !/^\d+\/\d+$/.test(row.destinationKey) ||
        typeof row.profile !== 'string' || preset(row.profile).id !== row.profile ||
        !RATES.includes(row.sampleRate) || !DEPTHS.includes(row.bitDepth) ||
        (preset(row.profile).capability && row.bitDepth === 24) ||
        !Number.isInteger(row.compression) || row.compression < 0 || row.compression > 8) continue;
      result.push({ stamp: row.stamp, libraryKey: row.libraryKey, destinationKey: row.destinationKey,
        profile: row.profile, sampleRate: row.sampleRate, bitDepth: row.bitDepth, compression: row.compression });
    }
  } catch (_) {
    return [];
  }
  return result;
}

export function matchJournal(items: Interrupted[], tracks: Track[], mask: number): RecoveryRow[] {
  const index = new Map<string, Track>();
  for (const track of tracks) {
    if (!track.info.stamp) continue;
    // Multiple folders can expose the same inode (hard links or overlapping roots).
    index.set(track.info.stamp + ':' + track.libraryKey, track);
    if (!index.has(track.info.stamp)) index.set(track.info.stamp, track);
  }
  return items.map((item: Interrupted, i: number): RecoveryRow => {
    const track = index.get(item.libraryKey ? item.stamp + ':' + item.libraryKey : item.stamp);
    const profile = preset(item.profile);
    const usable = !!track && (!item.libraryKey || item.libraryKey === track.libraryKey) &&
      (!profile.capability || (mask & profile.capability) !== 0) &&
      profile.accepts(track.info, item.sampleRate, item.bitDepth);
    return new RecoveryRow(item, usable ? track : undefined, i);
  });
}
