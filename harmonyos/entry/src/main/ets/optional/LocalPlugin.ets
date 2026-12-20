import { abilityAccessCtrl, bundleManager, common, pluginBundleManager } from '@kit.AbilityKit';
import { util } from '@kit.ArkTS';
import { preferences } from '@kit.ArkData';
import { deviceInfo } from '@kit.BasicServicesKit';
import { fileIo as fs, hash } from '@kit.CoreFileKit';
import { Https, httpsFile } from 'mwbkit';
import { choose, openTrack, releaseFile } from '../adapters/Files';
import { officialPlugin } from './OfficialPlugin';
import { readExact } from '../adapters/DownloadFile';
import { expectedPackage, matchingPlugin, PackageInfo, PLUGIN_BUNDLE, verifyPackage } from '../core/Extension';

interface Receipt {
  fingerprint: string;
  version: number;
}

export class LocalPlugin {
  private context: common.UIAbilityContext;
  private store: preferences.Preferences;
  readonly expected: PackageInfo;
  private net?: Https;
  private closed: boolean = false;
  private cancelled: boolean = false;

  constructor(context: common.UIAbilityContext) {
    this.context = context;
    const bytes = context.resourceManager.getRawFileContentSync('navidrome-package.json');
    this.expected = expectedPackage(util.TextDecoder.create('utf-8').decodeToString(bytes));
    this.store = preferences.getPreferencesSync(context, { name: 'mwb_plugins' });
  }

  close(): void {
    this.closed = true;
    this.net?.close();
  }

  cancelTransfer(): void {
    this.cancelled = true;
    this.net?.close();
  }

  supported(): boolean {
    if (deviceInfo.sdkApiVersion < 26 || !deviceInfo.apiAvailable('26.0.0')) return false;
    try {
      return abilityAccessCtrl.createAtManager().checkAccessTokenSync(this.context.applicationInfo.accessTokenId,
        'ohos.permission.kernel.SUPPORT_LOCAL_PLUGIN') === abilityAccessCtrl.GrantStatus.PERMISSION_GRANTED;
    } catch (_) {
      return false;
    }
  }

  private receipt(): Receipt {
    try {
      return { fingerprint: this.store.getSync('navidromePin', '') as string,
        version: this.store.getSync('navidromeVersion', 0) as number };
    } catch (_) {
      return { fingerprint: '', version: 0 };
    }
  }

  async installed(): Promise<string> {
    if (!this.supported()) return 'unsupported';
    if (deviceInfo.apiAvailable('26.0.0')) {
      try {
        const plugins = await pluginBundleManager.getAllLocalPluginInfoForSelf();
        const plugin = plugins.find((p: pluginBundleManager.PluginBundleInfo) => p.pluginBundleName === PLUGIN_BUNDLE);
        if (!plugin) return 'absent';
        const receipt = this.receipt();
        const modules = plugin.pluginModuleInfos.map((m: pluginBundleManager.PluginModuleInfo): string => m.moduleName);
        if (receipt.version !== this.expected.versionCode ||
          !matchingPlugin(plugin.pluginBundleName, plugin.versionCode, modules, this.expected, receipt.fingerprint) ||
          !bundleManager.getPluginBundlePathForSelf(PLUGIN_BUNDLE)) return 'incompatible';
        return 'local';
      } catch (_) {
        return 'unknown';
      }
    }
    return 'unsupported';
  }

  private async pick(): Promise<ArrayBuffer | undefined> {
    const files = await choose(this.context, false, 'plugin');
    if (files.length !== 1 || this.closed) return undefined;
    const file = await openTrack(files[0]);
    try {
      const info = await fs.stat(file.fd);
      if (!info.isFile() || info.size !== this.expected.bytes) {
        throw new Error('请选择同一开发包内的 mwbnavlocal.hsp');
      }
      return await readExact(file.fd, info.size);
    } catch (error) {
      if ((error as Error).message.startsWith('请选择')) throw error as Error;
      throw new Error('未能读取插件文件');
    } finally {
      await releaseFile(file);
    }
  }

  private async fetch(address: string, official: boolean, progress: (status: string) => void): Promise<ArrayBuffer> {
    const url = official ? '' : httpsFile(address, '.hsp');
    const net = new Https();
    this.net = net;
    try {
      if (official) return await officialPlugin(net, this.expected, progress);
      const reply = await net.send(url, false, { 'Accept-Encoding': 'identity' }, '', this.expected.bytes,
        canIUse('SystemCapability.Collaboration.RemoteCommunication'));
      if (reply.status !== 200 || (reply.encoding && reply.encoding.toLowerCase() !== 'identity')) throw new Error();
      return reply.body;
    } catch (error) {
      if (this.cancelled) throw new Error('下载已取消，未安装插件');
      if (official) {
        const message = (error as Error).message ?? '';
        if (/^[\u3400-\u9fff]/.test(message) || message.startsWith('GitHub ')) throw error as Error;
        throw new Error('未能读取在线插件，请检查网络或从文件安装');
      }
      throw new Error('未能下载插件，请使用可直接访问的 HTTPS 文件链接');
    } finally {
      net.close();
      this.net = undefined;
    }
  }

  async install(address: string, official: boolean, progress: (status: string) => void,
    beforeInstall: () => void): Promise<boolean> {
    this.cancelled = false;
    if (!this.supported() || this.closed || await this.installed() !== 'absent') throw new Error('请刷新插件状态');
    if (this.cancelled || this.closed) return false;
    const data = (address || official) ? await this.fetch(address, official, progress) : await this.pick();
    if (!data || this.closed || this.cancelled) return false;
    const path = this.context.cacheDir + '/mwb-plugin-' + util.generateRandomUUID(true) + '.hsp';
    try {
      const digest = hash.createHash('sha256');
      digest.update(data);
      verifyPackage(this.expected, data.byteLength, digest.digest());
      const file = await fs.open(path, fs.OpenMode.CREATE | fs.OpenMode.WRITE_ONLY | fs.OpenMode.NOFOLLOW);
      try {
        if (await fs.write(file.fd, data) !== data.byteLength) throw new Error('插件暂存未完成');
      } finally {
        await releaseFile(file);
      }
      verifyPackage(this.expected, (await fs.stat(path)).size, await hash.hash(path, 'sha256'));
      if (this.closed || this.cancelled) return false;
      beforeInstall();
      if (deviceInfo.apiAvailable('26.0.0')) {
        await pluginBundleManager.installLocalPlugin([path]);
        this.store.putSync('navidromePin', this.expected.sha256);
        this.store.putSync('navidromeVersion', this.expected.versionCode);
        this.store.flushSync();
        return true;
      }
      return false;
    } catch (error) {
      throw error as Error;
    } finally {
      try { await fs.unlink(path); } catch (_) { /* the installer may already have consumed the file */ }
    }
  }

  async uninstall(): Promise<void> {
    if (!this.supported() || this.closed) throw new Error('无法卸载插件');
    if (deviceInfo.apiAvailable('26.0.0')) {
      try {
        await pluginBundleManager.uninstallLocalPlugin(PLUGIN_BUNDLE);
        this.store.deleteSync('navidromePin');
        this.store.deleteSync('navidromeVersion');
        this.store.flushSync();
      } catch (error) {
        throw error as Error;
      }
    }
  }
}
