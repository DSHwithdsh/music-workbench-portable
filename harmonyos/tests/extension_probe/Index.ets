// Isolated simulated release. The public check only reads a checksum text file.
// No installation, bundle management, dynamic import or login in this project.
import { util } from '@kit.ArkTS';
import { hash } from '@kit.CoreFileKit';
import { resourceManager } from '@kit.LocalizationKit';
import { Https, Reply } from '../optional/Https';
import { fetchAsset, officialPlugin } from '../optional/OfficialPlugin';
import { expectedPackage, verifyPackage } from '../core/Extension';
import { Payload, pluginRelease } from '../core/ExtensionRelease';

function text(bytes: ArrayBuffer): string {
  return util.TextDecoder.create('utf-8').decodeToString(new Uint8Array(bytes));
}

function read(resources: resourceManager.ResourceManager, file: string): ArrayBuffer {
  return resources.getRawFileContentSync(file).slice().buffer as ArrayBuffer;
}

class Fixture extends Https {
  requestsSent: number = 0;
  private resources: resourceManager.ResourceManager;
  private expected: string;
  private corrupt: boolean;

  constructor(resources: resourceManager.ResourceManager, first: string, corrupt: boolean) {
    super();
    this.resources = resources;
    this.expected = first;
    this.corrupt = corrupt;
  }

  async send(url: string, post: boolean, headers: Record<string, string>, body: string, limit: number,
    inspectLocation: boolean = false): Promise<Reply> {
    const cdn = 'https://release-assets.githubusercontent.com/github-production-release-asset/10/abc?test=1';
    const asset = 'https://api.github.com/repos/DSHwithdsh/music-workbench-portable/releases/assets/';
    const order = [this.expected, asset + '1', cdn, asset + '2'];
    const files = ['release.json', '', 'checksum.txt', 'payload.bin'];
    const i = this.requestsSent++;
    if (url !== order[i] || post || body || headers['Authorization'] || inspectLocation !== (i === 1 || i === 3) ||
      (i === 2 && Object.keys(headers).length !== 1)) throw new Error('请求顺序或请求头错误');
    if (i === 1) return new Reply(302, new ArrayBuffer(0), '', '', '', '', cdn);
    const result = read(this.resources, files[i]);
    if (result.byteLength > limit) throw new Error('长度上限不符');
    if (i === 3 && this.corrupt) {
      const bytes = new Uint8Array(result);
      bytes[57] ^= 1;
    }
    return new Reply(200, result, '', '', '', 'identity');
  }
}

@Entry
@Component
struct Index {
  @State summary: string = '仅读取校验信息，不安装或加载组件';
  @State busy: boolean = false;

  async inspect(live: boolean): Promise<void> {
    if (this.busy) return;
    this.busy = true;
    this.summary = '正在核对';
    const net = new Https();
    try {
      if (live) {
        const checksum: Payload = {
          url: 'https://api.github.com/repos/DSHwithdsh/music-workbench-portable/releases/assets/898022139',
          size: 105,
          sha256: 'd358220a308560f7f0d7ce3d8310a29702c82ced8b813f363e48bf881d0a19a3'
        };
        const body = text(await fetchAsset(net, checksum));
        if (!body.trim().endsWith('  mw-ext-navidrome-1.1.0-windows-x64.zip')) throw new Error('公开文本不匹配');
        this.summary = 'PASS 公开校验文本 105 B';
        return;
      }
      const resources = this.getUIContext().getHostContext()!.resourceManager;
      const info = expectedPackage(text(read(resources, 'manifest.json')));
      const route = pluginRelease(info);
      const ok = new Fixture(resources, route, false);
      const payload = await officialPlugin(ok, info, (label: string) => { this.summary = label; });
      const sha = hash.createHash('sha256');
      sha.update(payload);
      verifyPackage(info, payload.byteLength, sha.digest());
      const bad = new Fixture(resources, route, true);
      let rejected: boolean = false;
      try {
        await officialPlugin(bad, info, (label: string) => { this.summary = label; });
      } catch (error) {
        rejected = (error as Error).message.includes('附件校验失败');
      }
      if (ok.requestsSent !== 4 || bad.requestsSent !== 4 || !rejected) throw new Error('未拦截损坏的组件');
      this.summary = 'PASS 合成发布记录 ' + payload.byteLength + ' B · 拦截单字节改动';
    } catch (_) {
      this.summary = 'FAIL 未通过核验';
    } finally {
      net.close();
      this.busy = false;
    }
  }

  build() {
    Column({ space: 14 }) {
      Text('组件传输验证').fontSize(21)
      Text(this.summary).id('probeResult').fontSize(14)
      Button('验证合成发布记录').enabled(!this.busy).onClick(() => { this.inspect(false); })
      Button('联网检查公开校验文本').enabled(!this.busy).onClick(() => { this.inspect(true); })
    }.width('100%').height('100%').padding(14).justifyContent(FlexAlign.Center)
  }
}
