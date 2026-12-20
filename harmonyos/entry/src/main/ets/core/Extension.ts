export const MODULE_NAME: string = 'navidrome';
export const PLUGIN_NAME: string = 'mwbnavlocal';
export const PLUGIN_BUNDLE: string = 'io.github.dshwithdsh.musicworkbench.navidrome';

export interface PackageInfo {
  bytes: number;
  sha256: string;
  versionName: string;
  versionCode: number;
}

export function expectedPackage(raw: string): PackageInfo {
  const item = JSON.parse(raw) as PackageInfo;
  if (!item || !Number.isInteger(item.bytes) || item.bytes < 1024 || item.bytes > 2 * 1024 * 1024 ||
    typeof item.sha256 !== 'string' || !/^[0-9a-f]{64}$/.test(item.sha256) ||
    !Number.isInteger(item.versionCode) || item.versionCode <= 0 ||
    typeof item.versionName !== 'string' || !/^\d+\.\d+\.\d+$/.test(item.versionName)) {
    throw new Error('缺少本版本的插件校验信息');
  }
  return item;
}

export function verifyPackage(info: PackageInfo, size: number, digest: string): void {
  if (size !== info.bytes || digest.toLowerCase() !== info.sha256) {
    throw new Error('插件与当前版本不匹配，未安装。请选择同一开发包里的 mwbnavlocal.hsp');
  }
}

export function matchingPlugin(bundle: string, version: number, modules: string[], info: PackageInfo,
  installedDigest: string): boolean {
  return bundle === PLUGIN_BUNDLE && version === info.versionCode && modules.length === 1 &&
    modules[0] === PLUGIN_NAME && installedDigest === info.sha256;
}

export function installError(code: number): string {
  if (code === 201) return '系统未授予安装外部插件的权限';
  if (code === 17700087) return '当前设备不支持外部插件';
  if (code === 17700016) return '设备空间不足，无法安装';
  if ([17700011, 17700048, 17700073].includes(code)) return '系统未能验证插件签名，请核对来源和版本';
  if (code === 17700017) return '已有更新版本，请先核对已安装的组件';
  if (code === 17700052) return '此设备不允许安装开发调试包';
  if (code === 17700101) return '系统未完成插件操作，请检查设备的外部插件服务（17700101）';
  return '系统未完成插件操作，请检查安装状态' + (code ? '（' + code.toString() + '）' : '');
}
