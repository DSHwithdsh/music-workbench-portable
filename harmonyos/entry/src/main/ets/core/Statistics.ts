import { Track, quality } from './Library';

export class FormatCount {
  name: string;
  count: number = 1;
  constructor(name: string) { this.name = name; }
}

// Pure function over the user's current selection of folders. No disk or network access.
export class Statistics {
  artists: number = 0;
  albums: number = 0;
  durationMs: number = 0;
  size: number = 0;
  pictures: number = 0;
  lyrics: number = 0;
  hiRes: number = 0;
  types: FormatCount[] = [];

  constructor(tracks: Track[]) {
    const names = new Set<string>();
    const albums = new Set<string>();
    const counts = new Map<string, FormatCount>();
    for (const t of tracks) {
      t.info.fields[1].forEach((name: string) => { if (name.trim()) names.add(name.trim()); });
      albums.add(t.albumKey);
      this.durationMs += t.info.durationMs;
      this.size += t.info.size;
      if (t.info.covers) this.pictures++;
      if (t.field(8).trim()) this.lyrics++;
      if (quality(t.info) === 'Hi-Res Lossless') this.hiRes++;
      const type = counts.get(t.info.format);
      if (type) type.count++;
      else counts.set(t.info.format, new FormatCount(t.info.format));
    }
    this.artists = names.size;
    this.albums = albums.size;
    counts.forEach((value: FormatCount) => this.types.push(value));
    this.types.sort((a: FormatCount, b: FormatCount) => b.count - a.count || a.name.localeCompare(b.name));
  }
}
