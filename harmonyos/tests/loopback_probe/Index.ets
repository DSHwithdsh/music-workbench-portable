// Disposable 2in1 connectivity lab. This file is never linked into MusicWorkbench.
import { common } from '@kit.AbilityKit';
import { BusinessError, deviceInfo } from '@kit.BasicServicesKit';
import { util } from '@kit.ArkTS';
import { hash } from '@kit.CoreFileKit';
import { http } from '@kit.NetworkKit';

const ROOT: string = 'https://127.0.0.1:SERVICE_PORT/v1';
const LENGTH: number = EXPECTED_LENGTH;
const BLOCK: number = BLOCK_BYTES;
const EXPECTED: string = 'EXPECTED_SHA256';

@Entry
@ComponentV2
struct Loopback {
  @Local state: string = '等待手动验证';
  @Local done: number = 0;
  @Local running: boolean = false;
  private live?: http.HttpRequest;
  @Local cancelled: boolean = false;

  aboutToDisappear(): void {
    this.stop();
  }

  private stop(): void {
    if (!this.running || this.cancelled) return;
    this.cancelled = true;
    this.state = '正在取消';
    this.live?.destroy();
    this.live = undefined;
  }

  private async get(certificate: string, start: number, end: number): Promise<ArrayBuffer> {
    const request = http.createHttp();
    this.live = request;
    try {
      const probe = start < 0;
      const options: http.HttpRequestOptions = {
        method: http.RequestMethod.GET, caData: certificate, usingCache: false, usingProxy: false,
        expectDataType: http.HttpDataType.ARRAY_BUFFER, usingProtocol: http.HttpProtocol.HTTP1_1,
        connectTimeout: 3500, readTimeout: 6000, maxLimit: BLOCK + 1024
      };
      if (deviceInfo.sdkApiVersion < 23) throw new Error('测试端要求 API 23 以上以禁用重定向');
      options.maxRedirects = 0;
      if (!probe) options.header = { 'Range': 'bytes=' + start.toString() + '-' + end.toString() };
      const reply = await request.request(ROOT + (probe ? '/ready' : '/fixture.wav'), options);
      if (reply.responseCode !== (probe ? 200 : 206) || !(reply.result instanceof ArrayBuffer)) {
        throw new Error('响应不符');
      }
      const data = reply.result as ArrayBuffer;
      if (probe) {
        if (util.TextDecoder.create('utf-8').decodeToString(new Uint8Array(data)) !== 'MWB-TEST-1') {
          throw new Error('服务标识不符');
        }
      } else {
        const headers = reply.header as Record<string, string>;
        const range = headers['content-range'] ?? headers['Content-Range'];
        if (range !== 'bytes ' + start.toString() + '-' + end.toString() + '/' + LENGTH.toString()) {
          throw new Error('分块范围不符');
        }
        if (data.byteLength !== end - start + 1) throw new Error('分块长度不符');
      }
      return data;
    } catch (error) {
      const reason = error as BusinessError;
      if (reason.code) throw new Error('连接未通过 · ' + reason.code.toString());
      throw new Error(reason.message || '响应验证失败');
    } finally {
      if (this.live === request) {
        this.live = undefined;
        request.destroy();
      }
    }
  }

  private async verify(): Promise<void> {
    if (this.running) return;
    this.running = true;
    this.cancelled = false;
    this.done = 0;
    this.state = '正在连接测试服务';
    try {
      const context = this.getUIContext().getHostContext() as common.UIAbilityContext;
      const raw = await context.resourceManager.getRawFileContent('public-ca.pem');
      const cert = util.TextDecoder.create('utf-8').decodeToString(raw);
      if (this.cancelled) return;
      await this.get(cert, -1, -1);
      const digest = hash.createHash('sha256');
      this.state = '正在接收合成音频';
      for (let pos = 0; pos < LENGTH && !this.cancelled; pos += BLOCK) {
        const chunk = await this.get(cert, pos, Math.min(LENGTH, pos + BLOCK) - 1);
        if (this.cancelled) return;
        digest.update(chunk);
        this.done += chunk.byteLength;
      }
      if (this.cancelled) return;
      if (this.done !== LENGTH || digest.digest().toLowerCase() !== EXPECTED) throw new Error('文件校验失败');
      this.state = '传输及 SHA-256 校验通过';
    } catch (error) {
      const cause = error as BusinessError;
      this.state = cause.code ? '连接未通过 · ' + cause.code.toString() : cause.message;
    } finally {
      if (this.cancelled) this.state = '已取消';
      this.running = false;
    }
  }

  build() {
    Column({ space: 16 }) {
      Text('本机传输验证').fontSize(24).fontWeight(FontWeight.Bold)
      Text('开发测试  /  仅合成音频').fontSize(15)
      Text(ROOT).fontSize(14)
      Progress({ value: this.done, total: LENGTH, type: ProgressType.Linear }).width('92%').color('#D61841')
      Text(this.done.toString() + ' / ' + LENGTH.toString() + ' 字节').fontSize(14)
      Text(this.state).fontSize(16).id('loopbackState')
      Button(this.running ? '取消' : '开始验证').id('loopbackRun').backgroundColor('#D61841')
        .enabled(!this.running || !this.cancelled)
        .onClick(() => {
          if (this.running) this.stop();
          else this.verify();
        })
      Text('不读取音乐库，无需登录。仅检查固定的本机端口。')
        .fontSize(13).lineHeight(20).width('90%').textAlign(TextAlign.Center)
    }.width('100%').height('100%').padding(22).justifyContent(FlexAlign.Center)
  }
}
