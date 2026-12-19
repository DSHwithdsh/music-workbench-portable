import { common } from '@kit.AbilityKit';
import { BusinessError } from '@kit.BasicServicesKit';
import { fileIo as fs, fileUri, picker } from '@kit.CoreFileKit';
import { Client } from './Client';
import { Transfer, readBlock } from './Transfer';

@ComponentV2
struct LabAction {
  @Require @Param label: string;
  @Require @Param keyName: string;
  @Param active: boolean = true;
  @Param primary: boolean = false;
  @Event invoke: () => void = () => {};

  build() {
    Button(this.label, { type: ButtonType.Normal }).id(this.keyName).fontSize(14).fontWeight(FontWeight.Medium)
      .enabled(this.active).opacity(this.active ? 1 : 0.48).borderRadius(9).height(39)
      .fontColor(this.primary ? $r('app.color.on_action') : $r('app.color.ink'))
      .backgroundColor(this.primary ? $r('app.color.action') : $r('app.color.raised'))
      .onClick(this.invoke)
  }
}

@Entry
@ComponentV2
struct Index {
  @Local state: string = '等待选择本次服务生成的公开连接文件';
  @Local fingerprint: string = '';
  @Local code: string = '';
  @Local connected: boolean = false;
  @Local folder: string = '';
  @Local seconds: number = 40;
  @Local count: number = 0;
  @Local busy: boolean = false;
  @Local pausable: boolean = false;
  @Local pending: boolean = false;
  @Local retryAck: boolean = false;
  @Local warning: boolean = false;
  @Local note: string = '';

  private client?: Client;
  private transfer?: Transfer;
  private directory?: fs.File;
  private path: string = '';
  private leaving: boolean = false;

  private fail(err: BusinessError): void {
    this.warning = true;
    this.state = err.code ? '操作中断 · 请检查目录与权限 · ' + err.code.toString() :
      (err.message || '操作中断，请检查文件和服务');
  }

  private async choose(folder: boolean): Promise<void> {
    if (this.busy || this.pending) return;
    this.busy = true;
    try {
      const context = this.getUIContext().getHostContext() as common.UIAbilityContext;
      const pick = new picker.DocumentViewPicker(context);
      const options = new picker.DocumentSelectOptions();
      options.selectMode = folder ? picker.DocumentSelectMode.FOLDER : picker.DocumentSelectMode.FILE;
      options.maxSelectNumber = 1;
      if (!folder) options.fileSuffixFilters = ['公开连接文件|.json'];
      const selected = await pick.select(options);
      if (this.leaving || selected.length !== 1 || !selected[0].startsWith('file://')) return;
      if (folder) {
        const path = new fileUri.FileUri(selected[0]).path;
        const next = await fs.open(path, fs.OpenMode.READ_ONLY | fs.OpenMode.DIR | fs.OpenMode.NOFOLLOW);
        if (this.directory) await fs.close(this.directory).catch(() => {});
        this.directory = next;
        this.path = path;
        this.folder = path.split('/').pop() || '所选目录';
        this.count = 0;
        this.note = '';
        this.state = '本次输出位置已选定';
      } else {
        const file = await fs.open(selected[0], fs.OpenMode.READ_ONLY);
        try {
          const attr = await fs.stat(file.fd);
          if (!attr.isFile() || attr.size < 128 || attr.size > 8192) throw new Error('公开连接文件大小不符');
          const client = new Client(await readBlock(file.fd, attr.size));
          this.client?.close();
          this.client = client;
          this.fingerprint = client.fingerprint;
          this.note = '';
          this.code = '';
          this.state = '请先与 Linux 终端核对指纹，确认后再配对';
        } finally {
          await fs.close(file);
        }
      }
      this.warning = false;
    } catch (err) {
      this.fail(err as BusinessError);
    } finally {
      this.busy = false;
      if (this.leaving) await this.release();
    }
  }

  private async connect(): Promise<void> {
    if (this.busy || this.connected || !this.client || this.code.length !== 6) return;
    this.busy = true;
    this.state = '正在核对服务身份';
    this.warning = false;
    const input = this.code;
    this.code = '';
    try {
      await this.client.pair(input);
      this.connected = true;
      this.state = '配对成功 · 可以开始验证';
    } catch (err) {
      this.fail(err as BusinessError);
    } finally {
      this.busy = false;
      if (this.leaving) await this.release();
    }
  }

  private selectSample(seconds: number): void {
    if (this.busy || this.pending || this.seconds === seconds) return;
    this.seconds = seconds;
    this.count = 0;
    this.warning = false;
    this.note = '';
    this.state = this.connected ? (this.folder ? '可以开始验证' : '请先选择输出目录') :
      (this.fingerprint ? '请先与 Linux 终端核对指纹，确认后再配对' : '等待选择本次服务生成的公开连接文件');
  }

  private async start(): Promise<void> {
    if (!this.connected || this.busy || !this.client || !this.directory) return;
    this.busy = true;
    this.warning = false;
    this.note = '';
    this.state = '正在核对测试任务';
    if (!this.transfer) {
      this.count = 0;
      this.transfer = new Transfer(this.client, this.path, this.directory.fd, this.seconds);
      this.pending = true;
    }
    const current = this.transfer;
    try {
      const done = await current.run((state: string, count: number, pausable: boolean) => {
        this.state = state;
        this.count = count;
        this.pausable = pausable;
      });
      if (done) {
        this.note = current.name + (current.note ? ' · ' + current.note : '');
        this.transfer = undefined;
        this.pending = false;
        this.retryAck = false;
      }
    } catch (err) {
      this.fail(err as BusinessError);
      this.count = current.offset;
      this.retryAck = current.receiptPending;
      this.note = this.retryAck ? '成品待回读与确认。重试不会再生成副本。' :
        (current.name ? '未确认收讫，请检查目录中可能不完整的 ' + current.name :
        '仅可在当前会话和原目录中继续。没有改用其他位置。');
      if (!this.leaving) await current.pauseRemote();
    } finally {
      this.pausable = false;
      this.busy = false;
      if (this.leaving) await this.release();
    }
  }

  private async cancel(): Promise<void> {
    if (this.busy || !this.transfer) return;
    this.busy = true;
    try {
      await this.transfer.cancel();
      this.note = this.transfer.note;
      this.state = this.retryAck ? '已停止确认，请在输出目录核对文件' : '任务已取消';
      this.transfer = undefined;
      this.pending = false;
      this.retryAck = false;
      this.warning = false;
      this.count = 0;
    } catch (err) {
      this.fail(err as BusinessError);
    } finally {
      this.busy = false;
      if (this.leaving) await this.release();
    }
  }

  private async disconnect(): Promise<void> {
    if (this.busy) return;
    this.busy = true;
    try {
      await this.release();
    } finally {
      this.busy = false;
    }
  }

  private async release(): Promise<void> {
    this.client?.close();
    this.client = undefined;
    this.note = '';
    if (this.transfer) {
      await this.transfer.close();
      this.note = this.transfer.note;
      this.transfer = undefined;
    }
    if (this.directory) {
      await fs.close(this.directory).catch(() => {});
      this.directory = undefined;
    }
    this.connected = false;
    this.pending = false;
    this.retryAck = false;
    this.fingerprint = '';
    this.path = '';
    this.folder = '';
    this.code = '';
    this.count = 0;
    this.warning = false;
    this.state = '本次会话已结束，重新配对前请重启测试服务';
  }

  aboutToDisappear(): void {
    this.leaving = true;
    if (this.transfer) this.transfer.stopRequested = true;
    this.client?.close();
    if (!this.busy) this.release();
  }

  @Builder
  heading(value: string) {
    Text(value).fontSize(17).fontWeight(FontWeight.Bold).fontColor($r('app.color.ink'))
  }

  build() {
    Scroll() {
      Column({ space: 14 }) {
        Row({ space: 10 }) {
          SymbolGlyph($r('sys.symbol.music')).fontSize(26).fontColor([$r('app.color.accent')])
          Text('同机传输验证').fontSize(25).fontWeight(FontWeight.Bold).fontColor($r('app.color.ink'))
          Blank()
          Text('仅合成音频  ·  127.0.0.1:17890').fontColor($r('app.color.muted')).fontSize(14)
        }.width('100%').padding({ bottom: 4 })
        Column({ space: 12 }) {
          Row() {
            this.heading('连接 Linux 服务')
            Blank()
            Text(this.connected ? '已配对' : '未配对').id('linkState').fontSize(14).fontColor($r('app.color.accent'))
          }.width('100%')
          Row({ space: 12 }) {
            LabAction({ label: '选择连接文件', keyName: 'openPair', active: !this.busy && !this.connected, primary: false, invoke: () => { this.choose(false); } })
            Text(this.fingerprint ? '指纹  ' + this.fingerprint : '选择服务生成的 JSON 文件')
              .fontSize(15).fontColor($r('app.color.ink')).id('fingerprint').layoutWeight(1)
            if (this.connected) {
              LabAction({ label: '断开', keyName: 'disconnect', active: !this.busy, primary: false, invoke: () => { this.disconnect(); } })
            }
          }.width('100%')
          if (!this.connected) {
            Row({ space: 12 }) {
              TextInput({ text: this.code, placeholder: '核对指纹后输入六位配对码' })
                .id('pairInput').type(InputType.NUMBER_PASSWORD).maxLength(6).showPasswordIcon(false)
                .enabled(!!this.fingerprint && !this.busy).height(40).layoutWeight(1).borderRadius(9)
                .backgroundColor($r('app.color.raised')).fontColor($r('app.color.ink'))
                .onChange((value: string) => { this.code = value; })
              LabAction({ label: '配对', keyName: 'pairService', active: !this.busy && this.code.length === 6, primary: true, invoke: () => { this.connect(); } })
            }.width('100%')
          }
        }.alignItems(HorizontalAlign.Start).width('100%').padding(20).borderRadius(16).backgroundColor($r('app.color.surface'))
        Column({ space: 14 }) {
          Row({ space: 8 }) {
            this.heading('合成 WAV')
            Text('44.1 kHz  /  16 位  /  双声道').fontSize(13).fontColor($r('app.color.muted'))
            Blank()
            ForEach([40, 180], (value: number) => {
              LabAction({ label: value.toString() + ' 秒', keyName: 'sec' + value.toString(), active: !this.pending && !this.busy, primary: this.seconds === value, invoke: () => { this.selectSample(value); } })
            })
          }.width('100%')
          Row({ space: 12 }) {
            LabAction({ label: '选择输出目录', keyName: 'openOutput', active: !this.busy && !this.pending, primary: false, invoke: () => { this.choose(true); } })
            Text(this.folder || '尚未选择 · 仅在本次会话中使用').fontSize(14).fontColor($r('app.color.muted'))
              .id('folder').layoutWeight(1).maxLines(1)
          }.width('100%')
          Progress({ value: this.count, total: 44 + 176400 * this.seconds, type: ProgressType.Linear })
            .width('100%').color($r('app.color.action')).backgroundColor($r('app.color.raised'))
          Row({ space: 10 }) {
            Text(this.count.toString() + ' / ' + (44 + this.seconds * 176400).toString() + ' 字节')
              .id('bytes').layoutWeight(1).fontSize(14).fontColor($r('app.color.muted'))
            if (this.pausable) {
              LabAction({ label: '暂停', keyName: 'pause', active: true, primary: false, invoke: () => {
                if (this.transfer) this.transfer.stopRequested = true;
                this.pausable = false;
                this.state = '正在暂停';
              } })
            } else {
              if (!this.busy && this.pending && !this.retryAck) {
                LabAction({ label: '取消任务', keyName: 'cancel', active: true, primary: false, invoke: () => { this.cancel(); } })
              }
              LabAction({ label: this.retryAck ? '重新确认' : this.pending ? '继续验证' : '开始验证', keyName: 'run', active: !this.busy && this.connected && !!this.folder, primary: true, invoke: () => { this.start(); } })
            }
          }.width('100%')
        }.width('100%').padding(20).borderRadius(16).backgroundColor($r('app.color.surface'))
        Text(this.state).id('result').fontSize(16).fontWeight(FontWeight.Medium)
          .fontColor(this.warning ? $r('app.color.danger') : $r('app.color.ink'))
        if (this.note) {
          Text(this.note).id('detail').fontSize(13).fontColor($r('app.color.muted'))
        }
      }.constraintSize({ maxWidth: 856 }).width('100%').padding(24).alignItems(HorizontalAlign.Start)
    }.width('100%').height('100%').backgroundColor($r('app.color.canvas'))
  }
}
