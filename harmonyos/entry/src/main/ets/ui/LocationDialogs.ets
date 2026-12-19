import { Workspace } from '../core/Workspace';
import { LibraryRoot } from '../core/Locations';
import { folderName } from '../adapters/Files';
import { Action, Caption, Heading, IconAction } from './Controls';

@ComponentV2
export struct LocationDialogs {
  @Require @Param model: Workspace;

  @Builder
  title(root: LibraryRoot, connected: boolean) {
    Row({ space: 12 }) {
      SymbolGlyph($r('sys.symbol.folder')).fontSize(22).fontColor([$r('app.color.accent')])
      Heading({ title: connected ? '设为默认音乐库？' : '音乐库已断开' })
      Blank()
      if (connected) {
        IconAction({ label: '取消选择音乐库', icon: $r('sys.symbol.xmark'),
          run: () => { this.model.locations.proposal = undefined; } })
      }
    }.width('100%')
    Text(folderName(root.uri)).fontSize(17).fontWeight(FontWeight.Medium).fontColor($r('app.color.accent'))
      .maxLines(2).textOverflow({ overflow: TextOverflow.Ellipsis }).width('100%')
  }

  @Builder
  question(root: LibraryRoot) {
    this.title(root, true)
    Text('设为默认后，每次启动都会扫描这个文件夹。音乐保留在原处，转码输出目录不变。')
      .fontSize(15).fontColor($r('app.color.ink')).lineHeight(24).width('100%')
    if (this.model.settings.library && !this.model.settings.library.matches(root)) {
      Caption({ value: '当前默认音乐库  ·  ' + folderName(this.model.settings.library.uri) })
    }
    Row({ space: 10 }) {
      Blank()
      Action({ label: '仅本次使用', run: () => { this.model.acceptLibrary(false); } })
      Action({ label: '设为默认', primary: true, run: () => { this.model.acceptLibrary(true); } })
    }.width('100%').margin({ top: 6 })
  }

  @Builder
  offline(root: LibraryRoot) {
    this.title(root, false)
    Text(this.model.locations.reason || '外置盘可能已移除，或目录权限已变化。请接回原设备，或另选音乐库。')
      .fontSize(15).fontColor($r('app.color.ink')).lineHeight(24).width('100%')
    Caption({ value: '另选位置后，可以决定是否设为默认。' })
    Row({ space: 10 }) {
      Action({ label: '稍后处理', run: () => { this.model.locations.missing = undefined; } })
      Blank()
      Action({ label: '另选位置', available: !this.model.picking && !this.model.scanning, run: () => {
        this.model.locations.missing = undefined;
        this.model.browse(true);
      } })
      Action({ label: '重新连接', primary: true, available: !this.model.picking && !this.model.scanning,
        run: () => { this.model.reconnectLibrary(root); } })
    }.width('100%').margin({ top: 6 })
  }

  build() {
    Column() {
      Column({ space: 14 }) {
        if (this.model.locations.proposal) {
          this.question(this.model.locations.proposal)
        } else if (this.model.locations.missing) {
          this.offline(this.model.locations.missing)
        }
      }.width(446).padding(24).borderRadius(20).backgroundColor($r('app.color.surface'))
      .alignItems(HorizontalAlign.Start)
    }.height('100%').width('100%').backgroundColor('#68000000').justifyContent(FlexAlign.Center)
  }
}

@ComponentV2
export struct LibraryStatus {
  @Require @Param model: Workspace;

  build() {
    Row({ space: 12 }) {
      SymbolGlyph($r('sys.symbol.folder')).fontSize(18).fontColor([$r('app.color.accent')])
      Text('音乐库不可用  ·  ' + folderName(this.model.locations.disconnected[0]?.uri ?? ''))
        .fontSize(14).fontColor($r('app.color.ink')).maxLines(1).textOverflow({ overflow: TextOverflow.Ellipsis })
        .layoutWeight(1)
      Action({ label: '检查连接', run: () => {
        this.model.locations.reason = '';
        this.model.locations.missing = this.model.locations.disconnected[0];
      } })
    }.width('100%').height(this.model.height < 620 ? 40 : 50).padding({ left: 16, right: 10 })
    .margin({ bottom: this.model.height < 620 ? 6 : 12 })
    .backgroundColor($r('app.color.surface')).borderRadius(12)
  }
}
