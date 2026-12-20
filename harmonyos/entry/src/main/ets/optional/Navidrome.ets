import { bundleManager, common } from '@kit.AbilityKit';
import { BusinessError } from '@kit.BasicServicesKit';
import { LengthMetrics } from '@kit.ArkUI';
import { Action, Heading, InfoBadge } from 'mwbkit';
import { installError, MODULE_NAME, PLUGIN_NAME } from '../core/Extension';
import { duration } from '../core/Library';
import { LocalPlugin } from './LocalPlugin';
import { MarketInstall } from './Market';

interface PanelHost {
  duration: (ms: number) => string;
}

@ComponentV2
export struct OptionalPanel {
  @Local view?: WrappedBuilder<[PanelHost]>;
  @Local ordinary: boolean = false;
  @Local local: string = '';
  @Local gallery: boolean = false;
  @Local working: string = '';
  @Local notice: string = '';
  @Local url: string = '';
  @Local linking: boolean = false;
  @Local confirm: boolean = false;
  @Local downloading: boolean = false;
  @Local marketBusy: boolean = false;
  private market?: MarketInstall;
  private plugin?: LocalPlugin;
  private closed: boolean = false;
  private host: PanelHost = { duration: duration };

  aboutToAppear(): void {
    this.closed = false;
    this.refresh();
  }

  aboutToDisappear(): void {
    this.closed = true;
    this.plugin?.close();
    this.market?.close();
    this.url = '';
  }

  @Computed get removable(): boolean {
    return this.local === 'local' || this.local === 'incompatible';
  }

  @Computed get label(): string {
    if (this.ordinary) return '已安装 · 系统分包';
    if (this.local === 'local') return '已安装 · 独立插件';
    if (this.local === 'incompatible') return '需要重新安装';
    if (this.local === 'unknown') return '状态待确认';
    return this.local ? '未安装' : '正在检查';
  }

  private context(): common.UIAbilityContext {
    return this.getUIContext().getHostContext() as common.UIAbilityContext;
  }

  private async detect(): Promise<string> {
    const info = await bundleManager.getBundleInfoForSelf(bundleManager.BundleFlag.GET_BUNDLE_INFO_WITH_HAP_MODULE |
      bundleManager.BundleFlag.GET_BUNDLE_INFO_WITH_APPLICATION);
    if (this.closed) return '';
    this.ordinary = info.hapModulesInfo.some((row: bundleManager.HapModuleInfo) => row.name === MODULE_NAME);
    this.gallery = info.appInfo.appDistributionType === 'app_gallery' &&
      canIUse('SystemCapability.AppGalleryService.Distribution.OnDemandInstall');
    try {
      if (!this.plugin) this.plugin = new LocalPlugin(this.context());
      this.local = await this.plugin.installed();
    } catch (_) {
      this.local = 'unknown';
    }
    if (this.ordinary || this.local !== 'absent') {
      this.linking = false;
      this.url = '';
    }
    return this.local;
  }

  private async refresh(): Promise<void> {
    if (this.closed || this.working) return;
    this.working = '正在检查安装状态';
    this.notice = '';
    this.confirm = false;
    try {
      await this.detect();
    } catch (_) {
      this.ordinary = false;
      this.local = 'unknown';
      this.notice = '暂时无法检查扩展，请稍后刷新';
    } finally {
      this.working = '';
    }
  }

  private async open(): Promise<void> {
    if (this.closed || this.working) return;
    this.working = '正在打开扩展';
    this.notice = '';
    this.confirm = false;
    try {
      // Never attempt to import an absent package. A missing HSP can terminate
      // the process before a rejected import promise can be observed.
      await this.detect();
      if (this.closed || (!this.ordinary && this.local !== 'local')) return;
      let name = this.ordinary ? MODULE_NAME : PLUGIN_NAME;
      const extension: ESObject = await import(name);
      if (!this.closed) this.view = extension.panel();
    } catch (_) {
      this.notice = '未能打开扩展，请核对版本并重新启动工作台';
    } finally {
      this.working = '';
    }
  }

  private async change(remove: boolean, address: string = '', official: boolean = false): Promise<void> {
    if (this.closed || this.working || !this.plugin || (remove && !this.confirm)) return;
    this.confirm = false;
    this.notice = '';
    this.working = remove ? '正在卸载' : official ? '正在查找配套的鸿蒙插件' : address ? '正在下载并核对插件' : '正在核对插件';
    this.downloading = false;
    const plugin = this.plugin;
    try {
      await this.detect();
      if (this.closed) return;
      if (remove) {
        if (!this.removable) return;
        await plugin.uninstall();
        await this.detect();
        this.notice = this.local === 'absent' ? '独立插件已卸载' : '请刷新确认卸载结果';
      } else {
        if (this.ordinary || this.local !== 'absent') return;
        this.downloading = official || !!address;
        const installed = await plugin.install(address, official, (status: string) => {
          if (!this.closed) this.working = status;
        }, () => {
          this.downloading = false;
          this.working = '核对通过，正在请求系统安装';
        });
        if (this.closed || !installed) return;
        const actual = await this.detect();
        this.notice = actual === 'local' ? '安装完成，点击打开扩展' : '请刷新确认安装结果';
      }
    } catch (error) {
      const code = (error as BusinessError).code;
      const text = (error as Error).message ?? '';
      this.notice = !code && (/^[\u3400-\u9fff]/.test(text) || text.startsWith('GitHub ')) ? text : installError(code);
    } finally {
      this.working = '';
      this.downloading = false;
    }
  }

  private installFromMarket(): void {
    if (this.closed || this.working || !this.gallery || this.ordinary || this.removable) return;
    this.working = '正在连接应用市场';
    this.notice = '';
    this.marketBusy = true;
    this.market = new MarketInstall((status: string) => { this.working = status; }, async (status: string) => {
      if (this.closed) return;
      this.marketBusy = false;
      this.working = '';
      await this.refresh();
      this.notice = status || (this.ordinary ? '安装完成，点击打开扩展' : '请稍后刷新扩展');
    });
    this.market.start(this.context());
  }

  @Builder
  manage() {
    Row({ space: 10 }) {
      Heading({ title: 'Navidrome' })
      InfoBadge({ text: this.label })
      Blank()
      if (this.ordinary || this.local === 'local') {
        Action({ label: '打开扩展', primary: true, available: !this.working, run: () => { this.open(); } })
      }
      Action({ label: '刷新扩展', available: !this.working, run: () => { this.refresh(); } })
    }.width('100%')
    if (this.working) {
      Row({ space: 10 }) {
        Text(this.working).fontSize(14).fontColor($r('app.color.muted')).layoutWeight(1)
        if (this.downloading) {
          Action({ label: '取消下载', run: () => { this.plugin?.cancelTransfer(); } })
        } else if (this.marketBusy) {
          Action({ label: '停止等待', run: () => { this.market?.cancel(); } })
        }
      }.width('100%')
    } else {
      if (this.removable) {
        if (this.confirm) {
          Text('仅卸载独立插件。若要删除已保存的连接，请先在扩展内断开并移除连接。')
            .fontSize(14).lineHeight(21).fontColor($r('app.color.ink'))
          Row({ space: 8 }) {
            Action({ label: '保留', run: () => { this.confirm = false; } })
            Action({ label: '确认卸载', run: () => { this.change(true); } })
          }
        } else {
          Action({ label: '卸载独立插件', run: () => { this.confirm = true; } })
        }
      }
      if (this.ordinary) {
        Text('系统分包由系统管理，可在扩展内停用。').fontSize(14).fontColor($r('app.color.muted'))
      } else if (!this.removable) {
        Text('连接自己的音乐服务器，浏览曲库、收藏、评分或将歌曲加入歌单。')
          .fontSize(14).lineHeight(21).fontColor($r('app.color.muted'))
        if (this.local === 'absent' || (this.gallery && this.local === 'unsupported')) {
          Flex({ wrap: FlexWrap.Wrap, space: { main: LengthMetrics.vp(8), cross: LengthMetrics.vp(8) } }) {
            if (this.gallery) {
              Action({ label: '从应用市场安装', primary: true, run: () => { this.installFromMarket(); } })
            }
            if (this.local === 'absent') {
              Action({ label: '在线安装', primary: !this.gallery, run: () => { this.change(false, '', true); } })
              Action({ label: '从文件安装', run: () => { this.change(false); } })
              Action({ label: this.linking ? '收起链接' : '通过链接安装', run: () => {
                this.linking = !this.linking;
                this.url = '';
                this.notice = '';
              } })
            }
          }
          if (this.local === 'absent') {
            if (this.linking) {
              Row({ space: 8 }) {
                TextInput({ text: this.url, placeholder: '插件的 HTTPS 直链（.hsp）' }).id('ndPackageUrl')
                  .layoutWeight(1).height(40).fontSize(15).maxLength(1024).borderRadius(10).enableAutoFill(false)
                  .backgroundColor($r('app.color.canvas')).fontColor($r('app.color.ink'))
                  .caretColor($r('app.color.accent')).onChange((value: string) => { this.url = value; })
                Action({ label: '下载并安装', available: !!this.url.trim(), primary: true,
                  run: () => { this.change(false, this.url.trim()); } })
              }.width('100%')
            }
            Text('在线安装只查询本项目的鸿蒙发行版。文件或直链请使用配套的 mwbnavlocal.hsp。')
              .fontSize(14).lineHeight(21).fontColor($r('app.color.muted'))
          }
        } else if (this.local === 'unsupported') {
          Text('当前设备可使用配套的 Navidrome 系统分包。安装后点击「刷新扩展」。')
            .fontSize(14).lineHeight(21).fontColor($r('app.color.muted'))
        } else {
          Text('暂时无法检查外部插件服务，请稍后刷新。').fontSize(14).fontColor($r('app.color.muted'))
        }
      }
      if (this.notice) {
        Text(this.notice).id('ndPackageNotice').fontSize(14).lineHeight(21).fontColor($r('app.color.accent'))
      }
    }
  }

  build() {
    if (this.view) {
      Row() {
        Action({ label: '返回扩展管理', run: () => { this.view = undefined; this.refresh(); } })
        Blank()
        InfoBadge({ text: this.label })
      }.width('100%')
      this.view.builder(this.host)
    } else {
      Column({ space: 12 }) {
        this.manage()
      }.width('100%').padding(20).backgroundColor($r('app.color.surface')).borderRadius(16)
      .alignItems(HorizontalAlign.Start)
    }
  }
}
