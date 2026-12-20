// Separate bundle, no peer device. Exercise the actual adapter callbacks with
// synthetic local data and the system's real window, storage and UTD objects.
import { common } from '@kit.AbilityKit';
import { deviceInfo } from '@kit.BasicServicesKit';
import { fileIo as fs, fileUri, hash } from '@kit.CoreFileKit';
import { hilog } from '@kit.PerformanceAnalysisKit';
import { harmonyShare, systemShare } from '@kit.ShareKit';
import { uniformTypeDescriptor } from '@kit.ArkData';
import { Lifecycle } from '../adapters/Lifecycle';
import { filePath } from '../adapters/Files';
import { Workspace } from '../core/Workspace';

const SAMPLE: string = '试音 #1 & 100%.wav';

function pause(ms: number): Promise<void> {
  return new Promise<void>((done: () => void) => { setTimeout(done, ms); });
}

async function until(check: () => boolean): Promise<void> {
  for (let n = 0; n < 140; n++) {
    if (check()) return;
    await pause(50);
  }
  throw new Error('callback timeout');
}

function ensure(value: boolean, name: string): void {
  if (!value) throw new Error(name);
}

class LocalFile implements harmonyShare.ReceivableTarget {
  source: string;
  scenario: string;
  rejected: boolean = false;
  dir: string = '';

  constructor(source: string, scenario: string) {
    this.source = source;
    this.scenario = scenario;
  }

  async receive(uri: string, cb: harmonyShare.ReceiveCallback): Promise<void> {
    this.dir = filePath(uri);
    ensure((await fs.listFile(this.dir)).length === 0, 'isolated directory');
    if (this.scenario === 'cancel') {
      cb.onResult?.(harmonyShare.ShareResultCode.CANCEL_BY_SENDER);
      return;
    }
    const path = this.dir + '/' + (this.scenario === 'extension' ? 'wrong.flac' : SAMPLE);
    await fs.copyFile(this.source, path);
    if (this.scenario === 'truncated') await fs.truncate(path, 11);
    if (this.scenario === 'extra') await fs.copyFile(this.source, this.dir + '/extra.wav');
    const record: systemShare.SharedRecord = { utd: uniformTypeDescriptor.UniformDataType.WAVEFORM_AUDIO,
      uri: fileUri.getUriFromPath(this.scenario === 'outside' ? this.source : path) };
    const data = new systemShare.SharedData(record);
    if (this.scenario === 'repeat') data.addRecord(record);
    cb.onDataReceived(data);
    cb.onResult?.(harmonyShare.ShareResultCode.SHARE_SUCCESS);
  }

  async reject(reason: harmonyShare.ReceivableErrorCode): Promise<void> {
    ensure(reason === 1, 'receive reject code');
    this.rejected = true;
  }

  getInfo(): harmonyShare.ReceivableTargetInfo {
    return {};
  }
}

class LocalTarget implements harmonyShare.SharableTarget {
  denied: boolean = false;
  data?: systemShare.SharedData;
  point: string;
  constructor(point: string) {
    this.point = point;
  }
  async share(data: systemShare.SharedData): Promise<void> {
    this.data = data;
  }
  async reject(reason: harmonyShare.SharableErrorCode): Promise<void> {
    ensure(reason === 1, 'send reject code');
    this.denied = true;
  }
  async clarifyNonShare(_info: harmonyShare.SharableErrorInfo): Promise<void> {}
  async updateShareData(_update: harmonyShare.UpdatedData): Promise<void> {}
  getInfo(): harmonyShare.SharableTargetInfo {
    if (!Lifecycle.main || this.point === 'unknown') return {};
    const rect = Lifecycle.main.getUIContext().getComponentUtils().getRectangleById('songShareCard');
    const x = Math.floor(rect.screenOffset.x + (this.point === 'inside' ? rect.size.width / 2 : -10));
    const y = Math.floor(rect.screenOffset.y + rect.size.height / 2);
    return { coordinate: { screenX: x, screenY: y } };
  }
}

@Entry
@ComponentV2
struct Index {
  @Local status: string = '等待测试窗口';
  private model: Workspace = new Workspace();

  aboutToAppear(): void {
    this.run().catch((error: Error) => {
      this.status = 'FAIL ' + this.status + ' ' + error.message;
      hilog.error(0, 'MWBTransferTest', '%{public}s', this.status);
    });
  }

  private async run(): Promise<void> {
    const context = this.getUIContext().getHostContext() as common.UIAbilityContext;
    await this.model.start(context);
    // The desktop opens on search. The receive action belongs to the library.
    this.model.endGuide(4);
    ensure(this.model.page === 4 && this.model.guide < 0, 'open library');
    const inbox = this.model.inbox;
    const share = this.model.sharing;
    // Give the simulator a chance to present its first-install desktop prompt.
    await pause(1600);
    await until(() => !!Lifecycle.main?.isFocused() && inbox.available);
    const path = context.filesDir + '/reference.wav';
    const audio = await context.resourceManager.getRawFileContent('synthetic.wav');
    const file = await fs.open(path, fs.OpenMode.CREATE | fs.OpenMode.WRITE_ONLY | fs.OpenMode.TRUNC);
    try {
      await fs.write(file.fd, audio.buffer);
    } finally {
      await fs.close(file);
    }
    const expected = await hash.hash(path, 'sha256');
    for (const scenario of ['cancel', 'outside', 'truncated', 'extra', 'repeat', 'extension', 'valid']) {
      this.status = 'receive ' + scenario;
      inbox.open();
      await inbox.listen();
      const current = inbox.active;
      if (!current || !current.registered || current.options.capabilities[0].maxSupportedCount !== 1) {
        throw new Error(inbox.message || 'registration');
      }
      const sender = new LocalFile(path, scenario);
      current.callback(sender);
      await until(() => !!inbox.ready || !!inbox.message);
      if (scenario !== 'valid') {
        ensure(!inbox.ready && !inbox.active, 'rejected data');
        await until(() => !fs.accessSync(sender.dir));
      } else {
        ensure(inbox.ready?.name === SAMPLE && !!inbox.ready?.temporary, 'verified song');
        this.model.acceptPhone();
        ensure(this.model.tracks.length === 1 && !this.model.settings.library, 'no permanent library');
      }
      const late = new LocalFile(path, 'valid');
      current.callback(late);
      await until(() => late.rejected);
      hilog.info(0, 'MWBTransferTest', 'PASS %{public}s', this.status);
    }
    const song = this.model.tracks[0];
    const points = deviceInfo.sdkApiVersion >= 26 ? ['outside', 'inside', 'unknown', 'changed'] : ['unknown', 'changed'];
    for (const point of points) {
      this.status = 'send ' + point;
      share.open(song);
      await share.listen();
      const current = share.registration;
      if (!current || !share.waiting) throw new Error(share.message || 'tap registration');
      if (point === 'changed') await fs.truncate(filePath(song.uri), 40);
      const receiver = new LocalTarget(point === 'changed' ? 'unknown' : point);
      current.callback(receiver);
      await until(() => receiver.denied || !!receiver.data);
      if (point === 'outside' || point === 'changed') {
        ensure(receiver.denied && !receiver.data, 'rejected tap');
      } else {
        const record = receiver.data?.getRecords()[0];
        if (!record?.uri || record.uri === song.uri || record.utd !== uniformTypeDescriptor.UniformDataType.WAVEFORM_AUDIO) {
          throw new Error('outbound record');
        }
        ensure(await hash.hash(filePath(record.uri), 'sha256') === expected, 'outbound audio');
      }
      const replay = new LocalTarget('unknown');
      current.callback(replay);
      await until(() => replay.denied);
      ensure(!share.waiting && !share.registration && !replay.data, 'single use');
      hilog.info(0, 'MWBTransferTest', 'PASS %{public}s', this.status);
    }
    this.status = 'cleanup';
    this.model.close();
    await until(() => !fs.accessSync(filePath(song.uri)));
    ensure(await hash.hash(path, 'sha256') === expected, 'reference remains intact');
    this.status = 'PASS 本地合成回调与文件检查 · 未连接手机';
    hilog.info(0, 'MWBTransferTest', 'PASS complete API %{public}d', deviceInfo.sdkApiVersion);
  }

  build() {
    Column({ space: 20 }) {
      Text('传送诊断 · 合成文件').fontSize(20)
      Text(this.status).id('songShareCard').width(400).height(100).fontSize(16)
    }.width('100%').height('100%').justifyContent(FlexAlign.Center)
  }
}
