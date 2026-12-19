import { checkSong, ServiceItem } from './Catalog';

// The destination comes from the user. A catalogue cannot set a server,
// credentials, query parameters or trust settings.
export function httpsBase(text: string): string {
  const wrong = '请输入完整的 HTTPS 目录地址，去掉账号、参数和片段';
  const raw = text.trim();
  const match = /^https:\/\/([a-z0-9.-]+)(?::([1-9][0-9]{0,4}))?(\/[^?#]*)?$/i.exec(raw);
  if (raw.length > 1024 || !match || (match[2] && Number(match[2]) > 65535)) throw new Error(wrong);
  const host = match[1].toLowerCase();
  const labels = host.split('.');
  if (host.length > 253 || labels.length < 2 || labels.some((s: string) =>
    !/^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$/.test(s))) throw new Error(wrong);
  if (!/^[a-z]/.test(labels[labels.length - 1]) && (labels.length !== 4 ||
    labels.some((s: string) => !/^(0|[1-9]\d{0,2})$/.test(s) || Number(s) > 255))) throw new Error(wrong);
  const path = (match[3] ?? '/').slice(1);
  const components = path.split('/');
  if (!components[components.length - 1]) components.pop();
  const base = 'https://' + host + (match[2] ? ':' + match[2] : '') + '/';
  try {
    return base + components.map((s: string) => {
      const segment = decodeURIComponent(s);
      if (!segment || segment === '.' || segment === '..' || /[\u0000-\u001f\u007f-\u009f/\\%?#]/.test(segment)) {
        throw new Error(wrong);
      }
      return encodeURIComponent(segment) + '/';
    }).join('');
  } catch (_) {
    throw new Error(wrong);
  }
}

export function bearer(text: string): string {
  if (text.length > 4096 || (text && !/^[A-Za-z0-9._~+\/-]+=*$/.test(text))) {
    throw new Error('请只输入文件服务提供的访问令牌');
  }
  return text;
}

export interface OriginRecord extends ServiceItem {
  object: string;
  path: string;
  allowExport: boolean;
  sha256: string;
}

export class HostedEntry {
  readonly path: string;
  readonly song: ServiceItem;
  readonly sha: string;

  constructor(row: OriginRecord, id: string) {
    if (!row || row.allowExport !== true || (row.path !== '' && row.path !== undefined) ||
      typeof row.sha256 !== 'string' || !/^[0-9a-f]{64}$/.test(row.sha256) || typeof row.object !== 'string' ||
      !row.object || row.object.length > 4096 || /%[a-fA-F0-9]{2}|[\u0000-\u001f\u007f-\u009f\\:]/.test(row.object)) {
      throw new Error('文件清单包含无效的对象或校验信息');
    }
    const parts = row.object.split('/');
    if (parts.length > 33 || parts.some((s: string) =>
      !s || s.length > 255 || s.startsWith('.') || s.toLowerCase() === 'tag-backups')) {
      throw new Error('文件清单包含无效的相对位置');
    }
    this.path = parts.map((s: string) => encodeURIComponent(s)).join('/');
    if (this.path.length > 8192) throw new Error('文件清单中的名称过长');
    this.sha = row.sha256;
    this.song = {
      asset_id: id, title: row.title, album: row.album ?? '', artist: row.artist ?? '',
      albumArtist: row.albumArtist ?? '', country: row.country ?? '', adamId: row.adamId ?? '',
      collectionId: row.collectionId ?? '', artistId: row.artistId ?? '', playlistId: row.playlistId ?? '',
      format: row.format, track: row.track ?? 0, disc: row.disc ?? 0, bytes: row.bytes,
      sampleRate: row.sampleRate ?? 0, bitDepth: row.bitDepth ?? 0
    };
    checkSong(this.song, new Set<string>(), []);
  }
}

export function availableRange(status: number, range: string, encoding: string, size: number,
  start: number, end: number, received: number, probe: boolean): boolean {
  if (status === 401) throw new Error('请检查文件服务的访问令牌');
  if (status === 403 || status === 404 || status === 410) {
    if (probe) return false;
    throw new Error('文件源已不再提供这首歌，请重新核对清单');
  }
  if (status === 429) throw new Error('文件服务访问频繁，请稍后再试');
  if (status >= 300 && status < 400) throw new Error('地址发生跳转，请填写文件服务的最终 HTTPS 目录');
  if (status >= 500) throw new Error('音乐来源暂时没有返回文件，请重试');
  if (status !== 206 || start < 0 || start > end || end >= size || received !== end - start + 1 ||
    (encoding && encoding.toLowerCase() !== 'identity') ||
    range !== 'bytes ' + start.toString() + '-' + end.toString() + '/' + size.toString()) {
    throw new Error('请检查清单中的文件大小，以及文件服务是否支持分段下载');
  }
  return true;
}
