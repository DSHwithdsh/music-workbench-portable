import { Workspace } from '../core/Workspace';
import { Downloads } from '../adapters/Downloads';
import { Action, Caption, Heading, InfoBadge } from './Controls';

@ComponentV2
export struct AMDLConnection {
  @Require @Param model: Workspace;
  @Require @Param downloads: Downloads;
  @Local pin: string = '';

  aboutToDisappear(): void {
    this.pin = '';
  }

  private submit(): void {
    if (this.pin.length !== 6 || this.downloads.pairing || this.model.picking) return;
    const code = this.pin;
    this.pin = '';
    this.downloads.pair(code);
  }

  build() {
    Scroll() {
      Column({ space: 14 }) {
        if (this.downloads.pendingSelection) {
          Row({ space: 10 }) {
            InfoBadge({ text: '已选择 ' + this.downloads.pendingSelection.toString() + ' 项' })
            Text('连接后只查询本次选择的歌曲或专辑。').fontColor($r('app.color.ink')).fontSize(14).layoutWeight(1)
            Action({ label: '返回搜索', run: () => this.model.go(0) })
          }.width('100%').padding(12).borderRadius(12).backgroundColor($r('app.color.tint'))
        }
        Column({ space: 14 }) {
          Row({ space: 10 }) {
            SymbolGlyph($r('sys.symbol.folder')).fontSize(23).fontColor([$r('app.color.accent')])
            Heading({ title: '导入已有下载' })
            Blank()
            InfoBadge({ text: '本机可用' })
          }.width('100%')
          Text('选取 Windows 或 Mac 版 logs 中的任务报告，或工作台成品清单。再选择音频所在目录，核对文件后即可选歌。')
            .fontSize(15).lineHeight(23).fontColor($r('app.color.muted'))
          Row({ space: 10 }) {
            Action({ label: this.downloads.reportCount ? '更换任务报告' : '选择任务报告',
              primary: !this.downloads.reportCount && !this.downloads.fingerprint,
              available: !this.model.picking && !this.downloads.actions && !this.downloads.pairing,
              run: () => { this.pin = ''; this.model.chooseArchive(false); } })
            if (this.downloads.reading) {
              Action({ label: '取消核对', run: () => this.downloads.cancelRead() })
            } else if (this.downloads.reportCount) {
              Action({ label: '选择成品目录', primary: true, available: !this.model.picking && !this.downloads.actions,
                run: () => { this.model.chooseArchive(true); } })
            }
          }.width('100%')
          if (this.downloads.message && this.downloads.reportMode) {
            Text(this.downloads.message).id('archiveMessage').fontSize(14).lineHeight(21)
              .fontColor(this.downloads.failure ? $r('app.color.danger') : $r('app.color.muted'))
          }
        }.width('100%').padding(18).alignItems(HorizontalAlign.Start).borderRadius(15)
        .backgroundColor($r('app.color.surface'))
        Column({ space: 14 }) {
          Row({ space: 12 }) {
            SymbolGlyph($r('sys.symbol.arrow_down_circle')).fontSize(24).fontColor([$r('app.color.accent')])
            Heading({ title: '连接工作台下载服务' })
            Blank()
            InfoBadge({ text: this.downloads.pairing ? '连接中' : '未连接' })
          }.width('100%')
          Text('在电脑上启动 Music 工作台的 AMDL 服务，选择它生成的 JSON 文件。核对服务窗口里的指纹后，输入六位配对码。')
            .fontSize(15).lineHeight(24).fontColor($r('app.color.muted'))
          Row({ space: 12 }) {
            Action({ label: this.downloads.fingerprint ? '更换连接文件' : '选择连接文件',
              primary: false, available: !this.model.picking && !this.downloads.pairing && !this.downloads.actions,
              run: () => { this.pin = ''; this.model.chooseConnection(); } })
            if (this.downloads.fingerprint) {
              Column({ space: 4 }) {
                Text('指纹  ' + this.downloads.fingerprint).fontSize(15).fontWeight(FontWeight.Medium)
                  .fontColor($r('app.color.ink')).id('pairFingerprint')
                Caption({ value: this.downloads.endpoint })
              }.alignItems(HorizontalAlign.Start).layoutWeight(1)
            }
          }.width('100%')
          if (this.downloads.fingerprint) {
            Row({ space: 12 }) {
              TextInput({ text: this.pin, placeholder: '六位配对码' }).id('pairInput').type(InputType.NUMBER_PASSWORD)
                .maxLength(6).inputFilter('[0-9]').height(40).layoutWeight(1).borderRadius(10).showPasswordIcon(false)
                .backgroundColor($r('app.color.canvas')).fontColor($r('app.color.ink')).caretColor($r('app.color.accent'))
                .enableAutoFill(false).copyOption(CopyOptions.None)
                .onChange((value: string) => { this.pin = value; }).onSubmit(() => this.submit())
              Action({ label: '配对', primary: true, available: this.pin.length === 6 && !this.downloads.pairing &&
                !this.model.picking, run: () => this.submit() })
            }.width('100%')
          }
          if (this.downloads.message && !this.downloads.reportMode) {
            Text(this.downloads.message).id('pairMessage').fontSize(14).lineHeight(21)
              .fontColor(this.downloads.failure ? $r('app.color.danger') : $r('app.color.muted'))
          }
        }.width('100%').padding(20).alignItems(HorizontalAlign.Start).borderRadius(15)
        .backgroundColor($r('app.color.surface'))
        Row({ space: 12 }) {
          Text('两种来源任选一种。搜索 Apple 曲库或处理本地文件可以跳过。')
            .fontSize(14).lineHeight(22).fontColor($r('app.color.muted')).layoutWeight(1)
          Action({ label: '使用指南', run: () => { this.model.guide = 1; } })
        }.width('100%')
      }.alignItems(HorizontalAlign.Start).width('100%')
    }.layoutWeight(1).width('100%').align(Alignment.TopStart)
  }
}
