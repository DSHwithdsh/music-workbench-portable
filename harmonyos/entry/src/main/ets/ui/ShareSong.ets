import { common } from '@kit.AbilityKit';
import { duration, fileSize } from '../core/Library';
import { Workspace } from '../core/Workspace';
import { shareSuffix } from '../core/Sharing';
import { Lifecycle } from '../adapters/Lifecycle';
import { Action, Caption, Heading, IconAction } from './Controls';

@ComponentV2
export struct ShareSong {
  @Require @Param model: Workspace;

  aboutToDisappear(): void {
    this.model.sharing.close();
  }

  @Builder
  preview() {
    Column({ space: 14 }) {
      Row() {
        Heading({ title: this.model.sharing.waiting ? '等待碰一碰' : '分享单曲' })
        Blank()
        IconAction({ icon: $r('sys.symbol.xmark'), label: '关闭分享', run: () => this.model.sharing.close() })
      }.width('100%')
      if (this.model.sharing.item) {
        Row({ space: 12 }) {
          if (this.model.cover && this.model.focus === this.model.sharing.item) {
            Image(this.model.cover).width(54).height(54).borderRadius(10).objectFit(ImageFit.Cover)
          } else {
            SymbolGlyph($r('sys.symbol.music_note_list')).fontSize(27)
              .fontColor([$r('app.color.accent')]).width(44)
          }
          Column({ space: 5 }) {
            Text(this.model.sharing.item.title).fontSize(16).fontWeight(FontWeight.Medium)
              .fontColor($r('app.color.ink')).maxLines(1).textOverflow({ overflow: TextOverflow.Ellipsis })
            Caption({ value: this.model.sharing.item.name })
            Caption({ value: this.model.sharing.item.info.format + '  ·  ' +
              duration(this.model.sharing.item.info.durationMs) + '  ·  ' + fileSize(this.model.sharing.item.info.size) })
          }.layoutWeight(1).alignItems(HorizontalAlign.Start)
        }.id('songShareCard').width('100%').padding(14).backgroundColor($r('app.color.tint')).borderRadius(14)
      }
      if (this.model.sharing.waiting) {
        Text('用同一华为账号的手机顶部轻触曲目卡片。系统未提供触点位置时，整个窗口都可响应。')
          .width('100%').fontSize(14).lineHeight(22).fontColor($r('app.color.ink'))
        Row() {
          Caption({ value: '仅一次 · 剩余 ' + this.model.sharing.remaining.toString() + ' 秒' })
          Blank()
          Action({ label: '停止等待', run: () => this.model.sharing.close() })
        }.width('100%')
      } else {
        Text(this.model.sharing.busy ? '正在校验并准备临时副本…' :
          this.model.sharing.message || '仅暂存并分享这一首原文件，含内嵌信息。请确认你有权分享。')
          .width('100%').fontSize(14).lineHeight(22).fontColor(this.model.sharing.message ?
            $r('app.color.danger') : $r('app.color.muted'))
        Row({ space: 10 }) {
          Blank()
          if (this.model.sharing.panel) {
            Action({ label: '系统分享', available: !this.model.sharing.busy, run: () => {
              this.model.sharing.showPanel(this.getUIContext().getHostContext() as common.UIAbilityContext);
            } })
          }
          if (this.model.sharing.knock && Lifecycle.main) {
            Action({ label: '碰一碰发送', primary: true, available: !this.model.sharing.busy,
              run: () => { this.model.sharing.listen(); } })
          }
        }.width('100%')
      }
    }.padding(18).width(368)
  }

  build() {
    Button('分享', { type: ButtonType.Normal })
      .id('shareTrack').accessibilityText('分享当前曲目')
      .fontSize(14).fontWeight(FontWeight.Medium).height(36).borderRadius(10).padding({ left: 15, right: 15 })
      .backgroundColor($r('app.color.raised')).fontColor($r('app.color.ink'))
      .enabled(!!this.model.focus && !!shareSuffix(this.model.focus) &&
        this.model.visible.includes(this.model.focus) && !this.model.picking)
      .onClick(() => { this.model.sharing.open(this.model.focus); })
      .bindPopup(this.model.sharing.opened, this.model.settings.materials.popup({
        builder: () => { this.preview(); },
        placement: Placement.Top,
        enableArrow: false,
        targetSpace: 9,
        focusable: true,
        autoCancel: true,
        mask: true,
        radius: 20,
        onStateChange: (event) => {
          if (!event.isVisible) this.model.sharing.close();
        }
      }, this.model.settings.lightSense))
  }
}
