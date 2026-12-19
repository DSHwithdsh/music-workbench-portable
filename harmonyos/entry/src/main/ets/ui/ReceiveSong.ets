import { duration, fileSize } from '../core/Library';
import { Workspace } from '../core/Workspace';
import { Action, Caption, Heading, IconAction } from './Controls';

@ComponentV2
export struct ReceiveSong {
  @Require @Param model: Workspace;

  aboutToDisappear(): void {
    this.model.inbox.close();
  }

  @Builder
  card() {
    Column({ space: 14 }) {
      Row() {
        Heading({ title: this.model.inbox.remaining ? '等待手机碰一碰' : '从手机接收' })
        Blank()
        IconAction({ icon: $r('sys.symbol.xmark'), label: '关闭接收', run: () => this.model.inbox.close() })
      }.width('100%')
      if (this.model.inbox.ready) {
        Column({ space: 7 }) {
          Text(this.model.inbox.ready.name).fontSize(16).fontWeight(FontWeight.Medium).fontColor($r('app.color.ink'))
            .maxLines(2).textOverflow({ overflow: TextOverflow.Ellipsis })
          Caption({ value: this.model.inbox.ready.info.format + '  ·  ' + duration(this.model.inbox.ready.info.durationMs)
            + '  ·  ' + fileSize(this.model.inbox.ready.info.size) })
        }.alignItems(HorizontalAlign.Start).width('100%').padding(14).borderRadius(12).backgroundColor($r('app.color.tint'))
      } else if (this.model.inbox.busy) {
        Row({ space: 12 }) {
          LoadingProgress().width(22).height(22).color($r('app.color.accent'))
          Caption({ value: '正在准备或校验文件…' })
        }.width('100%')
      } else {
        Text('在同一华为账号的手机上选中一首 WAV、FLAC、M4A 或 MP3，用手机顶部轻触本窗口。')
          .fontSize(14).lineHeight(22).width('100%').fontColor($r('app.color.ink'))
      }
      Text(this.model.inbox.message || '文件暂存在内置盘，退出后清理。如需保留，请在工作台用「整理」另存副本。')
        .fontSize(14).lineHeight(22).width('100%').fontColor(this.model.inbox.message ?
          $r('app.color.danger') : $r('app.color.muted'))
      Row({ space: 10 }) {
        if (this.model.inbox.remaining > 0) {
          Caption({ value: '仅一次 · 剩余 ' + this.model.inbox.remaining.toString() + ' 秒' })
        }
        Blank()
        if (this.model.inbox.ready) {
          Action({ label: '丢弃', run: () => this.model.inbox.close() })
          Action({ label: '加入工作台', primary: true, run: () => this.model.acceptPhone() })
        } else if (this.model.inbox.remaining > 0 || this.model.inbox.busy) {
          Action({ label: '停止接收', run: () => this.model.inbox.close() })
        } else {
          Action({ label: '开启接收 60 秒', primary: true, run: () => { this.model.inbox.listen(); } })
        }
      }.width('100%')
    }.padding(18).width(360)
  }

  build() {
    Button(this.model.narrow ? '接收' : '从手机接收', { type: ButtonType.Normal })
      .id('receiveSong').fontSize(14).fontWeight(FontWeight.Medium)
      .height(36).borderRadius(10).padding({ left: 14, right: 14 })
      .backgroundColor($r('app.color.surface')).fontColor($r('app.color.ink'))
      .enabled(!this.model.picking && !this.model.scanning)
      .onClick(() => {
        this.model.sharing.close();
        this.model.inbox.open();
      })
      .bindPopup(this.model.inbox.opened, this.model.settings.materials.popup({
        builder: () => { this.card(); },
        placement: Placement.Bottom,
        enableArrow: false,
        targetSpace: 9,
        focusable: true,
        autoCancel: !this.model.inbox.busy && !this.model.inbox.ready,
        mask: true,
        radius: 20,
        onStateChange: (event) => {
          if (!event.isVisible) this.model.inbox.close();
        }
      }, this.model.settings.lightSense))
  }
}
