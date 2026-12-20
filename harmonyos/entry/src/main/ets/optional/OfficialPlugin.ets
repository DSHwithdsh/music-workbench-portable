import { util } from '@kit.ArkTS';
import { hash } from '@kit.CoreFileKit';
import { Https } from 'mwbkit';
import { PackageInfo } from '../core/Extension';
import { assetLocation, checkAsset, checkSidecar, findPlugin, Payload, pluginRelease } from '../core/ExtensionRelease';

function text(bytes: ArrayBuffer): string {
  return util.TextDecoder.create('utf-8', { fatal: true }).decodeToString(new Uint8Array(bytes));
}

async function fetchAsset(net: Https, item: Payload): Promise<ArrayBuffer> {
  const limit = Math.max(4096, item.size);
  let reply = await net.send(item.url, false, {
    'User-Agent': 'MusicWorkbench-HarmonyOS', 'Accept': 'application/octet-stream',
    'X-GitHub-Api-Version': '2026-03-10', 'Accept-Encoding': 'identity'
  }, '', limit, true);
  const destination = assetLocation(reply.status, reply.location);
  if (destination) {
    // Keep the transfer on the cancellable RCP session, including the CDN
    // body. A second redirect must never be followed.
    reply = await net.send(destination, false, { 'Accept-Encoding': 'identity' }, '', limit, true);
    if (reply.status !== 200) throw new Error('插件下载地址不可用，未安装');
  }
  let actual: string;
  try {
    const digest = hash.createHash('sha256');
    digest.update(reply.body);
    actual = digest.digest();
  } catch (_) {
    throw new Error('无法校验下载的附件，未安装插件');
  }
  checkAsset(item, reply.status, reply.encoding, reply.body.byteLength, actual);
  return reply.body;
}

export async function officialPlugin(net: Https, info: PackageInfo,
  progress: (text: string) => void): Promise<ArrayBuffer> {
  const release = await net.send(pluginRelease(info), false, {
    'User-Agent': 'MusicWorkbench-HarmonyOS', 'Accept': 'application/vnd.github+json',
    'X-GitHub-Api-Version': '2026-03-10', 'Accept-Encoding': 'identity'
  }, '', 1024 * 1024, true);
  if (release.status === 404) throw new Error('当前版本尚未发布在线插件，可从文件安装配套插件');
  if (release.status === 403 || release.status === 429) throw new Error('GitHub 暂时限制访问，请稍后再试');
  if (release.status !== 200) throw new Error('无法读取插件发布信息，请稍后再试');
  const source = findPlugin(text(release.body), info);
  progress('正在核对官方校验文件');
  checkSidecar(text(await fetchAsset(net, source.checksum)), info);
  progress('正在下载 Navidrome · ' + Math.ceil(info.bytes / 1024).toString() + ' KiB');
  return fetchAsset(net, source.plugin);
}
