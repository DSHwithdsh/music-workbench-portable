import { Workspace } from '../core/Workspace';
import { Downloads } from '../adapters/Downloads';
import { Action, Caption, Heading, InfoBadge } from './Controls';

@ComponentV2
export struct AMDLConnection {
  @Require @Param model: Workspace;
  @Require @Param downloads: Downloads;
  @Local pin: string = '';
  @Local address: string = '';
  @Local token: string = '';

  private reset(): void {
    this.pin = '';
    this.address = '';
    this.token = '';
  }

  aboutToDisappear(): void {
    this.reset();
  }

  private submit(): void {
    if (this.pin.length !== 6 || this.downloads.pairing || this.model.picking) return;
    const code = this.pin;
    this.pin = '';
    this.downloads.pair(code);
  }

  private direct(): void {
    if (!this.address.trim() || this.model.picking || this.downloads.reading) return;
    const token = this.token;
    this.token = '';
    this.downloads.selectHosted(this.address, token);
  }

  @Builder
  directInputs() {
    TextInput({ text: this.address, placeholder: this.downloads.catalogueLink ?
      'https://music.example.com/files/catalog.json' : '文件服务目录，如 https://music.example.com/files/' })
      .id('originAddress').fontSize(15).height(40).maxLength(1024).borderRadius(10)
      .backgroundColor($r('app.color.canvas')).fontColor($r('app.color.ink')).caretColor($r('app.color.accent'))
      .enableAutoFill(false).onChange((value: string) => {
        if (value !== this.address) this.token = '';
        this.address = value;
      })
    Row({ space: 12 }) {
      TextInput({ text: this.token, placeholder: '访问令牌（可选，仅本次连接使用）' }).id('originBearer')
        .type(InputType.Password).maxLength(4096).fontSize(15).height(40).layoutWeight(1).borderRadius(10)
        .showPasswordIcon(false).enableAutoFill(false).copyOption(CopyOptions.None)
        .backgroundColor($r('app.color.canvas')).fontColor($r('app.color.ink')).caretColor($r('app.color.accent'))
        .onChange((value: string) => { this.token = value; }).onSubmit(() => this.direct())
      Action({ label: this.downloads.catalogueLink ? '读取并核对' : '核对可下载歌曲', primary: true, available: !!this.address.trim() && !this.model.picking,
        run: () => this.direct() })
    }.width('100%')
    Text(this.downloads.catalogueLink ? '仅读取该链接所在目录及其子目录的音乐。请使用可信的工作台清单直链。' :
      '确认地址属于自己的文件服务。这里无需 Apple 账号或密码。')
      .fontSize(14).lineHeight(21).fontColor($r('app.color.muted'))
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
            Heading({ title: this.downloads.hosted ? '直连 HTTPS 文件源' : '导入已有下载' })
            Blank()
            InfoBadge({ text: '无需配对' })
          }.width('100%')
          if (!this.downloads.hosted) {
            Text('可以选择 Windows 或 Mac 版的任务报告和成品目录，也可以粘贴工作台的 HTTPS 清单链接。')
              .fontSize(15).lineHeight(23).fontColor($r('app.color.muted'))
          }
          Row({ space: 10 }) {
            Action({ label: this.downloads.reportCount ? '更换报告或清单' : '选择任务报告或清单',
              primary: !this.downloads.hosted && !this.downloads.reportCount && !this.downloads.fingerprint,
              available: !this.model.picking && !this.downloads.actions && !this.downloads.pairing && !this.downloads.reading,
              run: () => { this.reset(); this.model.chooseArchive(false); } })
            if (!this.downloads.reading && !this.downloads.reportCount) {
              Action({ label: this.downloads.catalogueLink ? '收起链接' : '通过清单链接',
                available: !this.model.picking && !this.downloads.actions && !this.downloads.pairing,
                run: () => { this.reset(); this.downloads.beginReport(!this.downloads.catalogueLink); } })
            }
            if (this.downloads.reading) {
              Action({ label: '取消核对', run: () => this.downloads.cancelRead() })
            } else if (this.downloads.reportCount && !this.downloads.hosted) {
              Action({ label: '选择成品目录', primary: true, available: !this.model.picking && !this.downloads.actions,
                run: () => { this.model.chooseArchive(true); } })
            }
          }.width('100%')
          if (this.downloads.hosted && !this.downloads.reading) {
            this.directInputs()
          }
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
              primary: false, available: !this.model.picking && !this.downloads.pairing && !this.downloads.actions && !this.downloads.reading,
              run: () => { this.reset(); this.model.chooseConnection(); } })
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
          Text('选择一种下载来源即可。搜索 Apple 曲库或处理本地文件可以跳过。')
            .fontSize(14).lineHeight(22).fontColor($r('app.color.muted')).layoutWeight(1)
          Action({ label: '使用指南', run: () => { this.model.guide = 1; } })
        }.width('100%')
      }.alignItems(HorizontalAlign.Start).width('100%')
    }.layoutWeight(1).width('100%').align(Alignment.TopStart)
  }
}
