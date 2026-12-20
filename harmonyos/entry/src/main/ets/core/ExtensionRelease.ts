import { PROJECT, releasePage } from './Releases';
import { PackageInfo } from './Extension';

// Only the matching public HarmonyOS release can supply the official package.
// No account, download service or user-selected provider is involved.
export const PACKAGE_FILE: string = 'mwbnavlocal.hsp';
const API = 'https://api.github.com/repos/' + PROJECT + '/releases/';
const DOWNLOAD = 'https://github.com/' + PROJECT + '/releases/download/';

interface ReleaseAsset {
  id: number;
  name: string;
  size: number;
  state: string;
  digest: string;
  url: string;
  browser_download_url: string;
}

interface Version {
  tag_name: string;
  html_url: string;
  published_at: string;
  prerelease: boolean;
  draft: boolean;
  assets: ReleaseAsset[];
}

export interface Payload {
  url: string;
  size: number;
  sha256: string;
}

export interface PackageSource {
  plugin: Payload;
  checksum: Payload;
}

function tagFor(info: PackageInfo): string {
  const tag = 'v' + info.versionName + '+harmonyos';
  if (!releasePage(tag)) throw new Error('无法识别工作台版本');
  return tag;
}

export function pluginRelease(info: PackageInfo): string {
  return API + 'tags/' + encodeURIComponent(tagFor(info));
}

function artifact(assets: ReleaseAsset[], tag: string, name: string, max: number): Payload {
  const matches = assets.filter((asset: ReleaseAsset): boolean => !!asset && asset.name === name);
  if (matches.length !== 1) throw new Error('该版本未提供完整的 Navidrome 插件和校验文件');
  const row = matches[0];
  const url = API + 'assets/' + String(row.id);
  if (!Number.isSafeInteger(row.id) || row.id <= 0 || row.state !== 'uploaded' || row.url !== url ||
    !Number.isSafeInteger(row.size) || row.size < 1 || row.size > max ||
    typeof row.digest !== 'string' || !/^sha256:[a-f0-9]{64}$/.test(row.digest) ||
    (row.browser_download_url !== DOWNLOAD + encodeURIComponent(tag) + '/' + name &&
      row.browser_download_url !== DOWNLOAD + tag + '/' + name)) {
    throw new Error('插件附件的来源或校验信息不正确');
  }
  return { url: url, size: row.size, sha256: row.digest.slice(7) };
}

export function findPlugin(text: string, info: PackageInfo): PackageSource {
  const tag = tagFor(info);
  let row: Version;
  try {
    row = JSON.parse(text) as Version;
  } catch (_) {
    throw new Error('暂时无法读取扩展发布信息');
  }
  if (!row || row.tag_name !== tag || row.draft !== false || row.prerelease !== false ||
    typeof row.published_at !== 'string' || !Number.isFinite(Date.parse(row.published_at)) ||
    typeof row.html_url !== 'string' || row.html_url.replace(/\+|%2b/gi, '%2B') !== releasePage(tag) ||
    !Array.isArray(row.assets) || row.assets.length > 1000) {
    throw new Error('没有找到匹配的鸿蒙正式版');
  }
  const plugin = artifact(row.assets, tag, PACKAGE_FILE, info.bytes);
  const checksum = artifact(row.assets, tag, PACKAGE_FILE + '.sha256', 4096);
  if (plugin.size !== info.bytes || plugin.sha256 !== info.sha256 || plugin.url === checksum.url) {
    throw new Error('在线插件与当前工作台不匹配，请核对版本');
  }
  return { plugin: plugin, checksum: checksum };
}

// For a binary asset GitHub can stream the bytes or issue one short-lived
// redirect. Never forward headers, save or display that transient address.
export function assetLocation(status: number, location: string): string {
  if (status === 200) return '';
  if (status !== 302 || location.length > 8192 ||
    !/^https:\/\/(?:release-assets|objects)\.githubusercontent\.com\/github-production-release-asset(?:-[a-f0-9]+)?\/[0-9]+\/[a-zA-Z0-9_-]+(?:\?[^\s#\\]+)?$/.test(location) ||
    /[\u0000-\u001f\u007f-\u009f]/.test(location)) {
    throw new Error('插件下载地址不可用，未安装');
  }
  return location;
}

export function checkAsset(asset: Payload, status: number, encoding: string, count: number, digest: string): void {
  if (status !== 200 || (encoding && encoding.toLowerCase() !== 'identity') ||
    count !== asset.size || digest.toLowerCase() !== asset.sha256) {
    throw new Error('下载的附件校验失败，未安装插件');
  }
}

export function checkSidecar(text: string, info: PackageInfo): void {
  const parts = text.trim().split(/\s+/);
  if (parts.length !== 2 || parts[0] !== info.sha256 || parts[1] !== PACKAGE_FILE) {
    throw new Error('插件校验文件与工作台不一致，未安装');
  }
}
