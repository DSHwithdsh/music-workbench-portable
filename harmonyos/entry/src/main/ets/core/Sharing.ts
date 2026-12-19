import { Track } from './Library';

export const TAP_LIFETIME_MS: number = 60000;

// Only a verified, single local audio file may be handed to Share Kit.
// A library starts with many checkboxes selected. Those belong to batch jobs.
export function shareSuffix(item: Track): string {
  if (!item.uri.startsWith('file://') || !item.info.stamp || !Number.isSafeInteger(item.info.size) || item.info.size <= 0 ||
    item.name.length > 255 || /[/\\\u0000-\u001f\u007f\u202a-\u202e\u2066-\u2069]/.test(item.name)) return '';
  if (item.name.startsWith('.')) return '';
  const extension = item.name.slice(item.name.lastIndexOf('.')).toLowerCase();
  if (extension === '.flac' && item.info.format === 'FLAC') return extension;
  if (extension === '.wav' && item.info.format === 'WAV') return extension;
  if (extension === '.mp3' && item.info.format === 'MP3') return extension;
  if (extension === '.m4a' && (item.info.format === 'AAC' || item.info.format === 'ALAC')) return extension;
  return '';
}

export function insideShareCard(x: number, y: number, left: number, top: number, width: number, height: number): boolean {
  return Number.isFinite(x) && Number.isFinite(y) && Number.isFinite(left) && Number.isFinite(top) &&
    Number.isFinite(width) && Number.isFinite(height) && width > 0 && height > 0 &&
    x >= left && x < left + width && y >= top && y < top + height;
}

export class TapPermit {
  readonly id: number;
  private readonly issued: number;
  private readonly uri: string;
  private readonly stamp: string;
  private readonly root: string;
  private readonly key: string;
  private used: boolean = false;

  constructor(track: Track, id: number, issued: number) {
    this.id = id;
    this.issued = issued;
    this.uri = track.uri;
    this.stamp = track.info.stamp;
    this.root = track.libraryUri;
    this.key = track.libraryKey;
  }

  take(item: Track, windowId: number, now: number): boolean {
    if (this.used) return false;
    this.used = true;
    return windowId === this.id && windowId > 0 && now >= this.issued && now - this.issued < TAP_LIFETIME_MS &&
      item.uri === this.uri && item.info.stamp === this.stamp && item.libraryUri === this.root &&
      item.libraryKey === this.key && !!shareSuffix(item);
  }
}
