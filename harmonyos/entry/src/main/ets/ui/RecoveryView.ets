import { Workspace } from '../core/Workspace';
import { RecoveryRow } from '../core/Recovery';
import { describeDsp, preset } from '../core/Profiles';
import { folderName } from '../adapters/Files';
import { Action, Caption, Heading, OutputFolder } from './Controls';

@ComponentV2
export struct RecoveryView {
  @Require @Param model: Workspace;
  @Event close: () => void = () => {};
  @Local confirming: boolean = false;

  @Computed get matched(): RecoveryRow[] {
    return this.model.recoverable.filter((row: RecoveryRow) => !!row.source);
  }

  @Builder
  row(item: RecoveryRow) {
    Row({ space: 12 }) {
      SymbolGlyph(item.source ? $r('sys.symbol.checkmark_circle') : $r('sys.symbol.folder')).fontSize(18)
        .fontColor([item.source ? $r('app.color.accent') : $r('app.color.muted')])
      Column({ space: 5 }) {
        Text(item.source?.title ?? '等待原文件或对应编码器').maxLines(1).textOverflow({ overflow: TextOverflow.Ellipsis })
          .fontColor($r('app.color.ink')).fontSize(15)
        Caption({ value: preset(item.item.profile).title + '  ·  ' + describeDsp(item.item.sampleRate, item.item.bitDepth) })
      }.layoutWeight(1).alignItems(HorizontalAlign.Start)
      if (this.model.settings.output && item.item.destinationKey !== this.model.settings.outputKey) {
        Text('输出位置已更改').fontSize(13).fontColor($r('app.color.warn'))
      }
    }.height(62).width('100%').padding({ left: 14, right: 14 })
    .borderRadius(12).backgroundColor($r('app.color.surface'))
  }

  build() {
    Column({ space: 12 }) {
      Row({ space: 10 }) {
        Heading({ title: '核对上次转码' })
        Blank()
        Action({ label: '返回队列', run: this.close })
      }.width('100%')
      Text(this.matched.length === this.model.settings.recovery.length ?
        '请检查输出目录中是否已有成品或未完成的文件。从头转码将生成新副本。' :
        '请重新连接音乐库或添加原文件。只会为核对通过的曲目生成新副本。')
        .fontSize(14).lineHeight(21).fontColor($r('app.color.muted')).width('100%')
      OutputFolder({ model: this.model })
      List({ space: 8 }) {
        ForEach(this.model.recoverable, (item: RecoveryRow) => {
          ListItem() { this.row(item) }
        }, (item: RecoveryRow) => item.index.toString() + '/' + item.item.stamp + '/' + (item.source?.uri ?? ''))
      }.width('100%').layoutWeight(1)
      Row({ space: 10 }) {
        if (this.confirming) {
          Caption({ value: '仅清除恢复记录，文件保留' })
          Blank()
          Action({ label: '取消', run: () => { this.confirming = false; } })
          Action({ label: '确认清除', run: () => {
            this.model.queue.discardRecovery();
            this.close();
          } })
        } else {
          Action({ label: '清除记录', run: () => { this.confirming = true; } })
          Blank()
          if (this.model.settings.output && !this.model.compact) {
            Caption({ value: '写入  ' + folderName(this.model.settings.output).slice(0, 22) })
          }
          Action({ label: this.matched.length ? '从头转码 ' + this.matched.length.toString() + ' 首' : '等待核对', primary: true,
            available: this.matched.length > 0 && !this.model.queue.current && !!this.model.settings.output &&
              !this.model.scanning && !this.model.picking, run: () => {
              this.model.queue.restart(this.matched);
              this.close();
            } })
        }
      }.width('100%')
    }.width('100%').layoutWeight(1)
  }
}
