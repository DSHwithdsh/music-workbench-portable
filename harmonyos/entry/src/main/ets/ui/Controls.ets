import { Workspace } from '../core/Workspace';
import { folderName } from '../adapters/Files';

@ComponentV2
export struct Action {
  @Require @Param label: string;
  @Event run: () => void = () => {};
  @Param primary: boolean = false;
  @Param available: boolean = true;

  build() {
    Button(this.label, { type: ButtonType.Normal })
      .fontSize(14).fontWeight(FontWeight.Medium).height(36).borderRadius(10)
      .padding({ left: 15, right: 15 })
      .backgroundColor(this.primary ? $r('app.color.action') : $r('app.color.raised'))
      .fontColor(this.primary ? $r('app.color.on_action') : $r('app.color.ink'))
      .enabled(this.available).onClick(this.run)
  }
}

@ComponentV2
export struct IconAction {
  @Require @Param icon: Resource;
  @Require @Param label: string;
  @Event run: () => void = () => {};
  @Param available: boolean = true;

  build() {
    Button({ type: ButtonType.Circle }) {
      SymbolGlyph(this.icon).fontSize(19).fontColor([$r('app.color.ink')])
    }.width(34).height(34).backgroundColor(Color.Transparent)
    .id(this.label).accessibilityText(this.label).enabled(this.available).onClick(this.run)
  }
}

@ComponentV2
export struct Caption {
  @Require @Param value: string;

  build() {
    Text(this.value).fontSize(13).fontColor($r('app.color.muted')).maxLines(1)
      .textOverflow({ overflow: TextOverflow.Ellipsis })
  }
}

@ComponentV2
export struct Heading {
  @Require @Param title: string;

  build() {
    Text(this.title).fontSize(17).fontWeight(FontWeight.Medium).fontColor($r('app.color.ink'))
  }
}

@Builder
export function EmptyState(icon: Resource, title: string, hint: string) {
  Column({ space: 12 }) {
    SymbolGlyph(icon).fontSize(40).fontColor([$r('app.color.accent')])
    Heading({ title: title })
    Text(hint).fontColor($r('app.color.muted')).fontSize(14).lineHeight(22)
      .textAlign(TextAlign.Center).constraintSize({ maxWidth: 410 })
  }.padding(24).width('100%').layoutWeight(1).justifyContent(FlexAlign.Center)
}

@ComponentV2
export struct InfoBadge {
  @Require @Param text: string;

  build() {
    Text(this.text).fontSize(12).fontWeight(FontWeight.Medium).fontColor($r('app.color.accent'))
      .backgroundColor($r('app.color.tint')).borderRadius(6)
      .padding({ left: 8, right: 8, top: 4, bottom: 4 }).maxLines(1)
  }
}

@ComponentV2
export struct OutputFolder {
  @Require @Param model: Workspace;

  build() {
    Row({ space: 12 }) {
      SymbolGlyph($r('sys.symbol.folder')).fontSize(20).fontColor([$r('app.color.accent')])
      Column({ space: 4 }) {
        Text(this.model.settings.output ? folderName(this.model.settings.output) : '选择输出目录')
          .fontSize(15).fontWeight(FontWeight.Medium).fontColor($r('app.color.ink'))
          .maxLines(1).textOverflow({ overflow: TextOverflow.Ellipsis })
        Caption({ value: this.model.settings.output ?
          (this.model.settings.verifiedGrant ? '已持久授权 · 同名自动编号' :
            (this.model.settings.remembered ? '已记住位置 · 写入前复核权限' : '本次授权 · 同名自动编号')) :
          (this.model.settings.unavailableOutput ? '原目录未确认，请重新选择' : '成品写入新文件，保留原件') })
      }.alignItems(HorizontalAlign.Start).layoutWeight(1)
      Action({ label: this.model.settings.output ? '更换目录' : '选择目录', run: () => { this.model.chooseOutput(); }, primary: false, available: !this.model.queue.current && !this.model.picking })
    }.width('100%').backgroundColor($r('app.color.surface')).borderRadius(14).padding(16)
  }
}
