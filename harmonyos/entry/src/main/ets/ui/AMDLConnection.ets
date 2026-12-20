import { deviceInfo } from '@kit.BasicServicesKit';
import { statfs } from '@kit.CoreFileKit';
import { util } from '@kit.ArkTS';
import { freeSpaceHint, publicLinkBody } from '../core/DesktopService';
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
  @Local pasteMode: boolean = false;
  @Local publicLink: string = '';

  @Local step: number = 0;
  @Local startMode: number = 0;
  @Local free: string = '';
  private readonly api: number = deviceInfo.sdkApiVersion;

  private navigate(step: number): void {
    if (this.model.picking || this.downloads.pairing || this.downloads.reading || this.downloads.actions) return;
    this.reset();
    if (step === 0 || step === 1) this.downloads.clearIdentity();
    this.step = step;
    if (step === 1) {
      this.free = '正在检查应用缓存空间…';
      statfs.getFreeSize(this.downloads.cache).then((size: number) => {
        this.free = freeSpaceHint(size);
      }).catch(() => { this.free = freeSpaceHint(-1); });
    }
  }

  private reset(): void {
    this.publicLink = '';
    this.pasteMode = false;
    this.pin = '';
    this.address = '';
    this.token = '';
  }

  aboutToDisappear(): void {
    this.reset();
  }

  private importPublicLink(): void {
    if (!this.pasteMode || this.step !== 3 || this.downloads.pairing || this.model.picking) return;
    const raw = this.publicLink;
    this.publicLink = '';
    this.pin = '';
    try {
      const data = new util.Base64Helper().decodeSync(publicLinkBody(raw));
      this.downloads.identify(data.buffer as ArrayBuffer, true);
      this.pasteMode = false;
      this.downloads.checkDesktop();
    } catch (_) {
      this.downloads.clearIdentity();
      this.downloads.reportMode = false;
      this.downloads.status('未读到有效的连接文本。请只复制以 MWB2. 开头的一整行，不含指纹和配对码。', true);
    }
  }

  private submit(): void {
    if (this.pin.length !== 6 || this.downloads.pairing || this.model.picking) return;
    const code = this.pin;
    this.pin = '';
    this.downloads.pair(code, this.step === 3);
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

  @Builder
  connectionInputs() {
    Row({ space: 12 }) {
      Action({ label: this.downloads.fingerprint ? '更换连接文件' : '选择连接文件',
        primary: false, available: !this.model.picking && !this.downloads.pairing && !this.downloads.actions && !this.downloads.reading,
        run: () => { this.reset(); this.model.chooseConnection(this.step === 3); } })
      if (this.step === 3 && !this.pasteMode) {
        Action({ label: '粘贴连接文本', available: !this.model.picking && !this.downloads.pairing && !this.downloads.actions,
          run: () => { this.reset(); this.downloads.clearIdentity(); this.pasteMode = true; } })
      }
      if (this.downloads.fingerprint) {
        Column({ space: 4 }) {
          Text('指纹  ' + this.downloads.fingerprint).fontSize(15).fontWeight(FontWeight.Medium)
            .fontColor($r('app.color.ink')).id('pairFingerprint')
          Caption({ value: this.downloads.endpoint })
        }.alignItems(HorizontalAlign.Start).layoutWeight(1)
      }
    }.width('100%')
    if (this.step === 3 && this.pasteMode) {
      Row({ space: 12 }) {
        TextInput({ text: this.publicLink, placeholder: '粘贴以 MWB2. 开头的公开连接文本' }).id('desktopPublicText')
          .maxLength(8192).fontSize(15).height(40).layoutWeight(1).borderRadius(10)
          .backgroundColor($r('app.color.canvas')).fontColor($r('app.color.ink')).caretColor($r('app.color.accent'))
          .enableAutoFill(false).copyOption(CopyOptions.None)
          .onChange((value: string) => { this.publicLink = value; }).onSubmit(() => this.importPublicLink())
        Action({ label: '读取并检查', primary: true, available: !!this.publicLink.trim() && !this.model.picking,
          run: () => this.importPublicLink() })
      }.width('100%')
    }
    if (this.step === 3 && this.downloads.fingerprint) {
      Action({ label: this.downloads.pairing ? '正在连接…' : this.downloads.desktopReady ? '重新检查' : '检查连接',
        primary: !this.downloads.desktopReady, available: !this.downloads.pairing && !this.model.picking,
        run: () => { this.pin = ''; this.downloads.checkDesktop(); } })
    }
    if (this.downloads.fingerprint && (this.step === 0 || this.downloads.desktopReady)) {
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
  }

  @Builder
  sources() {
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
        Action({ label: '本机服务设置', primary: true, available: !this.model.picking && !this.downloads.pairing &&
          !this.downloads.reading && !this.downloads.actions, run: () => this.navigate(1) })
      }.width('100%')
      Text('已有运行中的服务？选择它生成的 JSON 文件，核对指纹后输入六位配对码。')
        .fontSize(15).lineHeight(24).fontColor($r('app.color.muted'))
      this.connectionInputs()
    }.width('100%').padding(20).alignItems(HorizontalAlign.Start).borderRadius(15)
    .backgroundColor($r('app.color.surface'))
    Row({ space: 12 }) {
      Text('选择一种下载来源即可。搜索 Apple 曲库或处理本地文件可以跳过。')
        .fontSize(14).lineHeight(22).fontColor($r('app.color.muted')).layoutWeight(1)
      Action({ label: '使用指南', run: () => { this.model.guide = 1; } })
    }.width('100%')
  }

  @Builder
  instruction(index: number, body: string) {
    Row({ space: 12 }) {
      Text(index.toString()).fontSize(14).fontWeight(FontWeight.Medium).fontColor($r('app.color.accent'))
        .width(26).height(26).textAlign(TextAlign.Center).borderRadius(13).backgroundColor($r('app.color.tint'))
      Text(body).fontSize(15).lineHeight(24).fontColor($r('app.color.ink')).layoutWeight(1)
        .copyOption(CopyOptions.LocalDevice)
    }.width('100%').alignItems(VerticalAlign.Top)
  }

  @Builder
  desktopSetup() {
    Column({ space: 18 }) {
      Row({ space: 12 }) {
        InfoBadge({ text: this.step.toString() + ' / 3' })
        Heading({ title: this.step === 1 ? '准备本机环境' : this.step === 2 ? '启动下载服务' : '检查连接并配对' })
        Blank()
        Action({ label: '稍后设置', available: !this.model.picking && !this.downloads.pairing,
          run: () => this.navigate(0) })
      }.width('100%')
      if (this.step === 1) {
        Text('系统 API ' + this.api.toString() + '   ·   ' + this.free)
          .fontSize(14).fontColor($r('app.color.muted')).id('desktopSpace')
        if (this.api < 26) {
          Text('以下步骤适用于提供 localhost 转发的鸿蒙 7 电脑。如果找不到该选项，可以返回使用清单链接或普通配对。')
            .fontSize(14).lineHeight(22).fontColor($r('app.color.ink')).padding(12)
            .backgroundColor($r('app.color.tint')).borderRadius(10)
        }
        this.instruction(1, '在应用市场安装「融合开发引擎」，打开后按提示设置自己的 Linux 账户。')
        this.instruction(2, '打开引擎设置，在「可选功能」中启用 localhost 转发，新增 TCP 端口 17890。')
        this.instruction(3, '解压工作台开发包，让 Linux 能读取解压后的文件夹。只读目录也可以用连接文本配对。')
        Text('应用只能检查服务是否连通。引擎安装、启动和共享设置需要你在系统中完成。')
          .fontColor($r('app.color.muted')).fontSize(14).lineHeight(21)
      } else if (this.step === 2) {
        Row({ space: 8 }) {
          Action({ label: '先试一首', primary: this.startMode === 0, run: () => { this.startMode = 0; } })
          Action({ label: '我的音乐目录', primary: this.startMode === 1, run: () => { this.startMode = 1; } })
          Action({ label: '在线清单', primary: this.startMode === 2, run: () => { this.startMode = 2; } })
        }.width('100%')
        if (this.startMode === 2) {
          this.instruction(1, '准备工作台 HTTPS 清单直链，确保引擎可以联网。终端提示时粘贴链接，服务会逐首核对。')
        } else if (this.startMode === 1) {
          this.instruction(1, '在解压目录中新建 Music 文件夹，只放入想提供的音乐。也可将命令中的 ./Music 改为可读目录。')
        } else {
          this.instruction(1, '开发包自带 3 分 12 秒的合成曲《落日回旋》。选这个模式只会提供这一首。')
        }
        this.instruction(2, '进入 openEuler 终端，用 cd 切换到解压后的开发包目录，复制并执行下面的命令。')
        Text(this.startMode === 2 ? 'bash service/start.sh --online' :
          this.startMode === 1 ? 'bash service/start.sh --share ./Music' : 'bash service/start.sh')
          .id('desktopCommand').fontFamily('monospace').fontSize(16).fontColor($r('app.color.ink'))
          .width('100%').padding(14).backgroundColor($r('app.color.canvas')).borderRadius(10)
          .copyOption(CopyOptions.LocalDevice)
        this.instruction(3, '终端显示指纹和配对码后保持开启，10 分钟内完成配对。要手动停止，请按 Ctrl+C。')
      } else {
        Text('选择新生成的 MWB-Link 文件。如果终端显示 MWB2. 开头的一行，也可以复制该行来连接。配对码每两分钟更新。')
          .fontColor($r('app.color.ink')).fontSize(15).lineHeight(23)
        this.connectionInputs()
        if (this.downloads.failure && !this.downloads.reportMode) {
          Text('请检查终端是否还在运行、TCP 17890 转发是否开启。服务重启后，请用新文件或新文本连接。')
            .fontColor($r('app.color.muted')).fontSize(14).lineHeight(22)
        } else {
          Text('一次只连接一台工作台。断开连接或正常关闭工作台时会通知服务停止，融合开发引擎会继续运行。')
            .fontColor($r('app.color.muted')).fontSize(14).lineHeight(22)
        }
      }
      Row({ space: 10 }) {
        if (this.step > 1) {
          Action({ label: '上一步', available: !this.model.picking && !this.downloads.pairing,
            run: () => this.navigate(this.step - 1) })
        }
        Blank()
        if (this.step < 3) {
          Action({ label: this.step === 1 ? '查看启动命令' : '服务已启动', primary: true,
            run: () => this.navigate(this.step + 1) })
        }
      }.width('100%')
    }.width('100%').padding(20).alignItems(HorizontalAlign.Start).borderRadius(15)
    .backgroundColor($r('app.color.surface'))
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
        if (this.step > 0) {
          this.desktopSetup()
        } else {
          this.sources()
        }
      }.alignItems(HorizontalAlign.Start).width('100%')
    }.layoutWeight(1).width('100%').align(Alignment.TopStart)
  }
}
