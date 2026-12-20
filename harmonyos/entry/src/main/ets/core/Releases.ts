import { harmonyVersion } from './Library';

export const PROJECT: string = 'DSHwithdsh/music-workbench-portable';
export const RELEASE_PAGE_SIZE: number = 50;

interface Entry {
  tag_name: string;
  draft: boolean;
  prerelease: boolean;
  published_at: string;
  html_url: string;
}

export function releaseList(page: number): string {
  if (!Number.isSafeInteger(page) || page < 1) throw new Error('页码无效');
  return 'https://api.github.com/repos/' + PROJECT + '/releases?per_page=' +
    RELEASE_PAGE_SIZE.toString() + '&page=' + page.toString();
}

// Construct the one allowed destination. Neither the description nor links
// supplied by a release asset can trigger a download or installation.
export function releasePage(tag: string): string {
  if (!harmonyVersion(tag)) return '';
  return 'https://github.com/' + PROJECT + '/releases/tag/' + tag.replace('+', '%2B');
}

export function newer(version: string, current: string): boolean {
  if (!harmonyVersion('v' + version + '+harmonyos') || !harmonyVersion('v' + current + '+harmonyos')) return false;
  const a = version.split('.');
  const b = current.split('.');
  for (let i = 0; i < 3; ++i) {
    if (a[i].length !== b[i].length) return a[i].length > b[i].length;
    if (a[i] !== b[i]) return a[i] > b[i];
  }
  return false;
}

export class HarmonyReleases {
  tag: string = '';
  version: string = '';

  // Prefer the greatest published version, even if maintenance releases
  // on other platforms or on older branches appear first.
  add(raw: string): boolean {
    const rows = JSON.parse(raw) as Entry[];
    if (!Array.isArray(rows) || rows.length > RELEASE_PAGE_SIZE) throw new Error('版本列表不完整');
    for (const row of rows) {
      if (!row || row.draft !== false || row.prerelease !== false || typeof row.tag_name !== 'string' ||
        row.tag_name.length > 64 || typeof row.published_at !== 'string' || !Number.isFinite(Date.parse(row.published_at)) ||
        typeof row.html_url !== 'string') continue;
      const tag = row.tag_name;
      const version = harmonyVersion(tag);
      if (!version || row.html_url.replace(/\+|%2b/gi, '%2B') !== releasePage(tag)) continue;
      if (!this.version || newer(version, this.version)) {
        this.tag = tag;
        this.version = version;
      }
    }
    return rows.length === RELEASE_PAGE_SIZE;
  }

  notice(current: string, skip: string, automatic: boolean): boolean {
    return !!this.tag && newer(this.version, current) && (!automatic || skip !== this.tag);
  }

  summary(current: string): string {
    if (!this.tag) return '暂未发布鸿蒙 PC 正式版';
    if (newer(this.version, current)) return '鸿蒙 PC ' + this.version + ' 已发布';
    if (current === this.version) return '当前已是最新鸿蒙 PC 版本';
    return '没有更新的鸿蒙 PC 正式版';
  }
}
