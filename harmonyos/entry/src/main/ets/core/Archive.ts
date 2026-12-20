import { label, matchesReference, Reference, references, ServiceItem, ServicePage, validExpectedDuration } from './Catalog';
import { trackOrder } from './DownloadPlan';
import { Track } from './Library';
import { HostedEntry, OriginRecord } from './Origin';

// Only the credentials-free, final-file subset of the two desktop reports.
// The original URL, machine name, absolute prefix and log text are discarded.
interface Receipt { path: string; sha256: string; }
interface ReportTask { url: string; status: string; verified: Receipt[]; }
interface Input { downloads?: ReportTask[]; version?: number; items?: OriginRecord[]; }

export class ArchiveEntry {
  paths: string[];
  sha: string;
  country: string = '';
  song: string = '';
  album: string = '';
  artist: string = '';
  playlist: string = '';
  durationMs?: number;

  constructor(paths: string[], sha: string) {
    this.paths = paths;
    this.sha = sha;
  }
}

export class ArchiveSelection {
  entries: ArchiveEntry[] = [];
  hosted: HostedEntry[] = [];
  omitted: number = 0;
  private pathBudget: number = 16 * 1024 * 1024;

  add(entry?: ArchiveEntry): void {
    if (!entry) {
      this.omitted++;
      return;
    }
    for (const path of entry.paths) this.pathBudget -= path.length;
    if (this.pathBudget < 0) throw new Error('路径过多，请分批核对或改用成品清单');
    this.entries.push(entry);
  }
}

function safeName(name: string): boolean {
  return !!name && !name.startsWith('.') && name.toLowerCase() !== 'tag-backups' &&
    !/[\x00-\x1f\x7f\\:]/.test(name) && name.length <= 255;
}

// Never pass an absolute path from JSON to the OS. For old receipts, try
// suffixes only inside the folder explicitly chosen in the second picker.
// There is no disk scan or fuzzy lookup. Every candidate must match SHA-256.
export function archivePaths(raw: string, portable: boolean): string[] {
  if (typeof raw !== 'string' || !raw || raw.length > 4096) return [];
  let path = raw;
  if (!portable) {
    const windows = /^[A-Za-z]:[\\/]/.test(raw);
    if (windows) path = raw.slice(3).replace(/\\/g, '/');
    else if (raw.startsWith('/') && !raw.startsWith('//')) path = raw.slice(1);
    else return [];
    if (windows && path.split('/').some((s: string) => s.endsWith('.') || s.endsWith(' '))) return [];
  }
  const parts = path.split('/');
  if (parts.length > 64 || !parts.every((s: string) => safeName(s))) return [];
  const name = parts[parts.length - 1];
  if (!/\.(wav|flac|m4a|mp3)$/i.test(name)) return [];
  if (portable) return parts.length > 33 ? [] : [path];
  if (parts.length < 2) return [];
  const candidates: string[] = [];
  for (let i = Math.max(1, parts.length - 33); i < parts.length; i++) {
    candidates.push(parts.slice(i).join('/'));
  }
  return candidates;
}

function goodDigest(value: string): boolean {
  return typeof value === 'string' && /^[0-9a-f]{64}$/.test(value);
}

function code(value?: string): boolean {
  return value === undefined || value === '' || (typeof value === 'string' && /^\d{1,20}$/.test(value));
}

function portableEntry(row: OriginRecord): ArchiveEntry | undefined {
  if (!row || row.allowExport !== true || (row.object !== undefined && row.object !== '') || !goodDigest(row.sha256) ||
    !code(row.adamId) || !code(row.collectionId) || !code(row.artistId) || !validExpectedDuration(row.durationMs) ||
    (row.playlistId !== undefined && (typeof row.playlistId !== 'string' ||
      (row.playlistId && !/^pl\.[a-zA-Z0-9-]{1,100}$/.test(row.playlistId)))) ||
    (row.country !== undefined && (typeof row.country !== 'string' || (row.country && !/^[a-z]{2}$/.test(row.country))))) {
    return undefined;
  }
  const paths = archivePaths(row.path, true);
  if (!paths.length) return undefined;
  const entry = new ArchiveEntry(paths, row.sha256);
  entry.country = row.country ?? '';
  entry.song = row.adamId ?? '';
  entry.album = row.collectionId ?? '';
  entry.artist = row.artistId ?? '';
  entry.playlist = row.playlistId ?? '';
  entry.durationMs = row.durationMs;
  return entry;
}

function recordedEntry(file: Receipt, url: string): ArchiveEntry | undefined {
  if (!file || !goodDigest(file.sha256) || typeof url !== 'string' || url.length > 4096 ||
    !/^https:\/\/music\.apple\.com\/[a-z]{2}\/(album|song|playlist)\/[^\s\\]+$/i.test(url)) return undefined;
  const paths = archivePaths(file.path, false);
  if (!paths.length) return undefined;
  const base = url.split('#')[0];
  const main = base.split('?')[0];
  if (/%2f|\/\.\.?\//i.test(main)) return undefined;
  try {
    const group = references(main)[0];
    const entry = new ArchiveEntry(paths, file.sha256);
    entry.country = group.country;
    if (group.kind === 'album') entry.album = group.id;
    if (group.kind === 'playlist') entry.playlist = group.id;
    if (group.kind === 'song') entry.song = group.id;
    const query = base.slice(main.length + 1).split('&').filter((s: string) => s.split('=')[0] === 'i');
    if (query.length > 1) return undefined;
    if (query.length === 1) {
      if (!/^i=\d{1,20}$/.test(query[0])) return undefined;
      const id = query[0].slice(2);
      if (entry.song && id !== entry.song) return undefined;
      entry.song = id;
    }
    return entry;
  } catch (_) {
    return undefined;
  }
}

export function archiveSelection(raw: string, allowHosted: boolean = false): ArchiveSelection {
  let data: Input;
  try {
    data = JSON.parse(raw.replace(/^\uFEFF/, '')) as Input;
  } catch (_) {
    throw new Error('无法读取 JSON，请选择完整的工作台任务报告或成品清单');
  }
  const selection = new ArchiveSelection();
  if (data && Array.isArray(data.downloads) && !data.items && data.downloads.length <= 10000) {
    let count = 0;
    for (const task of data.downloads) {
      if (!task || !['完成', '已跳过'].includes(task.status) || !Array.isArray(task.verified) || !task.verified.length) {
        selection.omitted++;
        continue;
      }
      count += task.verified.length;
      if (count > 10000) throw new Error('一次最多核对 10000 份成品');
      for (const file of task.verified) {
        selection.add(recordedEntry(file, task.url));
      }
    }
  } else if (data && data.version === 1 && Array.isArray(data.items) && !data.downloads && data.items.length <= 10000) {
    const remote = allowHosted && data.items.some((r: OriginRecord) => !!r && !!r.object);
    const paths = new Set<string>();
    for (const row of data.items) {
      if (!remote) {
        selection.add(portableEntry(row));
        continue;
      }
      if (row && row.allowExport === false) {
        selection.omitted++;
        continue;
      }
      try {
        const id = (selection.hosted.length + 1).toString(16).padStart(32, '0');
        const file = new HostedEntry(row, id);
        if (paths.has(file.path)) throw new Error('重复文件');
        paths.add(file.path);
        selection.hosted.push(file);
      } catch (_) {
        throw new Error('请检查 HTTPS 清单，文件记录不完整、重复或混用了本地路径');
      }
    }
  } else {
    throw new Error('请选择工作台 0.4.1 任务报告或本地成品清单');
  }
  if (!selection.entries.length && !selection.hosted.length) throw new Error('没有可核对的成品。请确认任务已完成并包含文件校验值');
  return selection;
}

export function hostedCatalogue(text: string): ArchiveSelection {
  const selection = archiveSelection(text, true);
  if (!selection.hosted.length || selection.entries.length) {
    throw new Error('该链接不含远程歌曲。请用「选择任务报告或清单」打开本地报告');
  }
  return selection;
}

export function archiveSong(entry: ArchiveEntry, track: Track, id: string): ServiceItem {
  if (entry.song && track.info.adamId && entry.song !== track.info.adamId) {
    throw new Error('报告中的歌曲编号和文件标签不一致');
  }
  const item: ServiceItem = {
    asset_id: id, title: label(track.title), album: label(track.field(2)), artist: label(track.field(1)),
    albumArtist: label(track.field(3)), track: track.number(4), disc: track.number(5),
    adamId: entry.song || track.info.adamId || '', collectionId: entry.album, artistId: entry.artist,
    playlistId: entry.playlist, country: entry.country, format: track.info.format,
    sampleRate: track.info.sampleRate, bitDepth: track.info.bits, bytes: track.info.size
  };
  if (entry.durationMs !== undefined) item.durationMs = entry.durationMs;
  return item;
}

export function archiveCounts(songs: ServiceItem[], links: Reference[]): number[] {
  return links.map((r: Reference) => {
    const ids = new Set<string>();
    for (const song of songs) {
      if (matchesReference(song, r)) ids.add(song.adamId || song.asset_id);
    }
    return ids.size;
  });
}

export function archiveQuery(songs: ServiceItem[], term: string, links: Reference[], kind: string,
  format: string, offset: number): ServicePage {
  const words = term.trim().toLowerCase().split(/\s+/);
  const selected = songs.filter((song: ServiceItem) => {
    if (format && song.format !== format) return false;
    if (!term) return true;
    const performers = song.artist + ' ' + (song.albumArtist ?? '');
    const text = (kind === 'song' ? song.title : kind === 'album' ? song.album : kind === 'artist' ? performers :
      song.title + ' ' + song.album + ' ' + performers).toLowerCase();
    return words.every((word: string) => text.includes(word));
  });
  const ordered = trackOrder(selected, links);
  const unmatched = links.filter((link: Reference) => !selected.some((s: ServiceItem) => matchesReference(s, link))).length;
  return { items: ordered.slice(offset, offset + 50), total: ordered.length, offset: offset, unmatched: unmatched };
}
