import nativeAudio from 'libworkbench.so';
import { folderName } from '../adapters/Files';
import { describeDsp } from '../core/Profiles';
import { Workspace } from '../core/Workspace';
import { THEMES, VERSION } from '../adapters/Settings';
import { Action, Caption, Heading, InfoBadge, OutputFolder } from './Controls';

@ComponentV2
export struct SettingsPage {
  @Require @Param model: Workspace;
  @Local notes: boolean = false;
  private mediaVersions: string = nativeAudio.versions();

  @Builder
  themeChoice(index: number) {
    Action({ label: THEMES[index], primary: this.model.settings.theme === index, run: () => {
      this.model.settings.applyTheme(index);
      this.model.settings.save();
    } })
  }

  @Builder
  preferencesPanel() {
    Column({ space: 15 }) {
      Row({ space: 8 }) {
        Heading({ title: '外观' })
        Blank()
        this.themeChoice(0)
        this.themeChoice(1)
        this.themeChoice(2)
      }.width('100%')
      Divider().color($r('app.color.line'))
      if (this.model.settings.materials.api >= 26) {
        Row({ space: 10 }) {
          Heading({ title: '沉浸光感' })
          Blank()
          if (this.model.settings.materials.available) {
            Caption({ value: this.model.settings.lightSense ? '播放滑块和下拉菜单 · 强度跟随系统' : '已关闭' })
            Toggle({ type: ToggleType.Switch, isOn: this.model.settings.lightSense })
              .id('lightSense').accessibilityText('沉浸光感').selectedColor($r('app.color.action'))
              .onChange((value: boolean) => {
                this.model.settings.lightSense = value;
                this.model.settings.save();
              })
          } else {
            Caption({ value: '当前设备未提供此效果' })
          }
        }.width('100%')
        Divider().color($r('app.color.line'))
      }
      Row({ space: 12 }) {
        Heading({ title: '试听音量' })
        Blank()
        Slider({ value: this.model.settings.volume, min: 0, max: 100, step: 1 })
          .id('settingsVolume').width('35%').height(32).trackThickness(4)
          .attributeModifier(this.model.settings.lightSense ? this.model.settings.materials.slider :
            this.model.settings.materials.plainSlider)
          .trackColor($r('app.color.track')).selectedColor($r('app.color.accent'))
          .blockSize({ width: 14, height: 14 }).blockColor($r('app.color.accent'))
          .onChange((n: number) => this.model.playback.volume(n))
        Text(this.model.settings.volume.toString() + '%').width(42).fontSize(14).fontColor($r('app.color.ink'))
          .textAlign(TextAlign.End)
      }.width('100%')
      Divider().color($r('app.color.line'))
      Row({ space: 12 }) {
        Heading({ title: '本地转码' })
        Blank()
        Caption({ value: this.model.activeProfile.title + ' · ' +
          describeDsp(this.model.settings.sampleRate, this.model.settings.bitDepth) })
        Action({ label: '调整预设', run: () => this.model.go(2) })
      }.width('100%')
    }.width('100%').padding(18).borderRadius(14).backgroundColor($r('app.color.surface'))
  }

  @Builder
  logs() {
    Column({ space: 12 }) {
      Row({ space: 12 }) {
        Action({ label: '返回设置', run: () => { this.model.showLog = false; } })
        Heading({ title: '本机日志' })
        Blank()
        Caption({ value: '保留最近 80 条' })
        Action({ label: '清空日志', run: () => {
          this.model.settings.entries = [];
          this.model.settings.save();
        }, available: this.model.settings.entries.length > 0 })
      }.width('100%')
      if (!this.model.settings.entries.length) {
        Text('日志已清空').fontSize(15).fontColor($r('app.color.muted')).layoutWeight(1)
      } else {
        List({ space: 5 }) {
          ForEach(this.model.settings.entries, (event: string, index: number) => {
            ListItem() {
              Row({ space: 18 }) {
                Text(event.slice(0, 8)).fontSize(13).fontFamily('monospace').fontColor($r('app.color.muted'))
                Text(event.slice(10)).fontSize(14).fontColor($r('app.color.ink')).lineHeight(22).layoutWeight(1)
              }.width('100%').padding({ top: 6, bottom: 6 })
            }
          }, (event: string, index: number) => index.toString() + event)
        }.width('100%').layoutWeight(1).borderRadius(14).backgroundColor($r('app.color.surface')).padding(16)
      }
    }.width('100%').layoutWeight(1)
  }

  @Builder
  aboutPanel() {
    Column({ space: 12 }) {
      Row({ space: 10 }) {
        Image($r('app.media.app_icon')).width(42).height(42)
        Column({ space: 5 }) {
          Heading({ title: 'Music 工作台  ' + VERSION })
          Caption({ value: 'HarmonyOS PC  ·  ' + this.mediaVersions })
        }.layoutWeight(1).alignItems(HorizontalAlign.Start)
        Action({ label: '使用指南', run: () => { this.model.guide = 0; } })
        Action({ label: this.notes ? '收起说明' : '版本说明', run: () => { this.notes = !this.notes; } })
      }.width('100%')
      Divider().color($r('app.color.line'))
      Row({ space: 10 }) {
        Column({ space: 5 }) {
          Text('启动时检查更新').fontSize(15).fontColor($r('app.color.ink'))
          Caption({ value: '只查看 GitHub 上的鸿蒙 PC 正式版' })
        }.layoutWeight(1).alignItems(HorizontalAlign.Start)
        Toggle({ type: ToggleType.Switch, isOn: this.model.settings.autoUpdateReminder })
          .id('autoUpdateReminder').accessibilityText('启动时检查更新').selectedColor($r('app.color.action'))
          .onChange((enabled: boolean) => this.model.updates.remind(enabled))
        Action({ label: this.model.updates.busy ? '取消检查' : '检查更新',
          run: () => {
            if (this.model.updates.busy) this.model.updates.cancel();
            else this.model.updates.check();
          } })
      }.width('100%')
      if (this.model.updates.summary || this.model.updates.busy) {
        Row({ space: 8 }) {
          Text(this.model.updates.busy ? '正在检查鸿蒙 PC 版本…' : this.model.updates.summary)
            .id('releaseMessage').layoutWeight(1).fontSize(14).lineHeight(22)
            .fontColor(this.model.updates.failed ? $r('app.color.danger') : $r('app.color.ink'))
          if (this.model.updates.tag) {
            Action({ label: '查看发行说明', primary: true, run: () => { this.model.viewUpdate(); } })
            if (this.model.settings.autoUpdateReminder && this.model.settings.skippedRelease !== this.model.updates.tag) {
              Action({ label: '跳过此版本', run: () => this.model.updates.skip() })
            }
          }
        }.width('100%')
      }
      if (this.notes) {
        Divider().color($r('app.color.line'))
        Text('0.1.0 开发版支持 Apple 曲库搜索、导入已有下载、配对下载服务、下载队列、本地扫描、专辑浏览、试听、WAV、FLAC 与 ALAC 互转、CUE 分轨、标签副本及 LRC 导出。可用时提供系统 AAC 和 MP3 编码。设置默认音乐库后，下次启动会重新检查并扫描。')
          .fontSize(14).lineHeight(23).fontColor($r('app.color.ink'))
        Text('本软件使用 FFmpeg 项目提供的库，遵循 LGPL v2.1 或更高版本。源码与构建说明见项目的 HarmonyOS 目录。')
          .fontSize(14).lineHeight(23).fontColor($r('app.color.muted'))
        Text('更新通道为 +harmonyos。发现新版后可以打开发行说明，应用不会自动下载安装包。')
          .fontSize(14).lineHeight(23).fontColor($r('app.color.muted'))
      }
    }.width('100%').padding(18).borderRadius(14).backgroundColor($r('app.color.surface'))
    .alignItems(HorizontalAlign.Start)
  }

  build() {
    if (this.model.showLog) {
      this.logs()
    } else {
      Scroll() {
        Column({ space: 12 }) {
          if (this.model.settings.writeFailed) {
            Text('无法存取本机偏好，设置可能不会保留。').fontSize(14).fontColor($r('app.color.danger'))
          }
          this.preferencesPanel()
          Row({ space: 10 }) {
            Column({ space: 6 }) {
              Heading({ title: '默认音乐库' })
              Caption({ value: this.model.settings.library ? folderName(this.model.settings.library.uri) :
                '可选本机或外置盘，下次启动自动扫描' })
            }.alignItems(HorizontalAlign.Start).layoutWeight(1)
            if (this.model.settings.library) {
              Action({ label: '取消默认', run: () => { this.model.locations.forget(); },
                available: !this.model.picking && !this.model.scanning && !this.model.writing })
            }
            Action({ label: '选择音乐库', run: () => { this.model.browse(true); },
              available: !this.model.picking && !this.model.scanning })
          }.width('100%').padding(18).borderRadius(14).backgroundColor($r('app.color.surface'))
          OutputFolder({ model: this.model })
          if (this.model.settings.output || this.model.settings.unavailableOutput) {
            Row({ space: 10 }) {
              Blank()
              Caption({ value: '移除授权不会删除已有文件' })
              Action({ label: '忘记目录', run: () => { this.model.clearOutput(); },
                available: !this.model.writing && !this.model.picking })
            }.width('100%')
          }
          Row({ space: 12 }) {
            Column({ space: 5 }) {
              Heading({ title: '操作日志' })
              Caption({ value: '仅在本机记录操作类型、状态和数量' })
            }.alignItems(HorizontalAlign.Start).layoutWeight(1)
            InfoBadge({ text: this.model.settings.entries.length.toString() + ' 条' })
            Action({ label: '查看日志', run: () => { this.model.showLog = true; } })
          }.width('100%').padding(18).borderRadius(14).backgroundColor($r('app.color.surface'))
          this.aboutPanel()
          Text('Ctrl+O  添加文件      Ctrl+Shift+O  扫描文件夹      Ctrl+P  播放 / 暂停      Ctrl+1–7  切换页面')
            .fontSize(13).fontColor($r('app.color.muted')).lineHeight(21).padding(6)
        }.width('100%')
      }.layoutWeight(1).width('100%').align(Alignment.TopStart)
    }
  }
}
