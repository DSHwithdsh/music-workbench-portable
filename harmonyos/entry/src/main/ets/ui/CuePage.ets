import { Workspace } from '../core/Workspace';
import { CuePart, CueSheet, cueTime } from '../core/Cue';
import { two } from '../core/Library';
import { Action, Caption, Heading, InfoBadge, OutputFolder } from './Controls';

@ComponentV2
export struct CuePage {
  @Require @Param model: Workspace;
  @Require @Param sheet: CueSheet;

  build() {
    Column({ space: 12 }) {
      Row({ space: 10 }) {
        Action({ label: '返回转码', run: () => { this.model.sheet = undefined; } })
        Heading({ title: 'CUE 分轨预览' })
        InfoBadge({ text: this.sheet.parts.length.toString() + ' 轨' })
        Blank()
        Action({ label: 'FLAC', primary: this.model.splitType === 'flac', run: () => { this.model.splitType = 'flac'; } })
        Action({ label: 'WAV', primary: this.model.splitType === 'wav', run: () => { this.model.splitType = 'wav'; } })
      }.width('100%')
      if (this.model.height > 565) {
        OutputFolder({ model: this.model })
      }
      Column({ space: 10 }) {
        Row({ space: 12 }) {
          Column({ space: 4 }) {
            Text(this.sheet.title).fontSize(17).fontWeight(FontWeight.Medium).fontColor($r('app.color.ink'))
              .maxLines(1).textOverflow({ overflow: TextOverflow.Ellipsis })
            Caption({ value: '整轨  /  ' + this.sheet.source.name })
          }.layoutWeight(1).alignItems(HorizontalAlign.Start)
          if (!this.model.narrow) {
            Caption({ value: '每秒 75 帧，按 INDEX 01 切分' })
          }
          Action({ label: '重新载入', run: () => { this.model.loadCue(); }, available: !this.model.picking })
        }.width('100%')
        Divider().color($r('app.color.line'))
        List({ space: 6 }) {
          ForEach(this.sheet.parts, (part: CuePart) => {
            ListItem() {
              Row({ space: 14 }) {
                InfoBadge({ text: two(part.index) })
                Column({ space: 5 }) {
                  Text(part.stem + '.' + this.model.splitType).fontSize(15).fontColor($r('app.color.ink'))
                    .maxLines(1).textOverflow({ overflow: TextOverflow.Ellipsis })
                  Caption({ value: part.edits[1] || this.sheet.source.artist })
                }.layoutWeight(1).alignItems(HorizontalAlign.Start)
                Caption({ value: cueTime(part.firstTick) + '  –  ' +
                  (part.endTick < 0 ? '曲终' : cueTime(part.endTick)) })
              }.width('100%').height(55)
            }
          }, (part: CuePart) => part.index.toString() + '/' + part.title + '/' + part.firstTick.toString())
        }.width('100%').layoutWeight(1)
      }.layoutWeight(1).width('100%').padding(16).borderRadius(14).backgroundColor($r('app.color.surface'))
      Row({ space: 12 }) {
        if (this.model.height <= 565) {
          Action({ label: this.model.settings.output ? '更换目录' : '选择目录', run: () => { this.model.chooseOutput(); },
            available: !this.model.queue.current && !this.model.picking })
        }
        if (!this.model.narrow || this.model.height > 565) {
          Caption({ value: '保留封面和多值标签，同名自动编号' })
        }
        Blank()
        Action({ label: '开始分轨', primary: true, run: () => this.model.split(),
          available: !!this.model.settings.output && !this.model.picking && !this.model.scanning })
      }.width('100%')
    }.layoutWeight(1).width('100%')
  }
}
