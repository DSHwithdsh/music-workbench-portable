import { DownloadPage } from './DownloadPage';
import { DownloadList } from './DownloadList';
import { Workspace } from '../core/Workspace';
import { RecoveryView } from './RecoveryView';
import { AudioOptions } from './AudioOptions';
import { describeDsp, Preset } from '../core/Profiles';
import { Job } from '../adapters/Queue';
import { folderName } from '../adapters/Files';
import { Action, InfoBadge, Caption, EmptyState, Heading, OutputFolder } from './Controls';
import { CuePage } from './CuePage';
import { TrackList } from './LibraryPage';

@ComponentV2
export struct ConvertPage {
  @Require @Param model: Workspace;
  @Local editing: boolean = false;

  @Builder
  audioOptions() {
    Action({ label: '音频参数', run: () => { this.editing = true; } })
  }

  @Builder
  profile() {
    Select(this.model.profiles.map((item: Preset): SelectOption => ({ value: item.title })))
      .id('transcodeProfile').value(this.model.activeProfile.title)
      .selected(this.model.profiles.findIndex((item: Preset) => item.id === this.model.settings.profile))
      .font({ size: 14, weight: FontWeight.Medium }).fontColor($r('app.color.accent'))
      .backgroundColor($r('app.color.tint')).height(36)
      .selectedOptionFontColor($r('app.color.accent')).selectedOptionBgColor($r('app.color.tint'))
      .attributeModifier(this.model.settings.lightSense ? this.model.settings.materials.select :
        this.model.settings.materials.plainSelect)
      .onSelect((index: number) => {
        if (!this.model.profiles[index]) return;
        this.model.settings.profile = this.model.profiles[index].id;
        this.model.settings.saveSoon();
      })
  }

  @Builder
  cueButton() {
    Action({ label: 'CUE 分轨', run: () => { this.model.loadCue(); },
      available: !!this.model.focus?.canSplit && !this.model.picking && !this.model.scanning })
  }

  @Builder
  options() {
    Column({ space: 10 }) {
      Row({ space: 10 }) {
        Heading({ title: '转码预设' })
        Blank()
        this.cueButton()
        this.audioOptions()
        this.profile()
      }.width('100%')
      Row({ space: 10 }) {
        Caption({ value: describeDsp(this.model.settings.sampleRate, this.model.settings.bitDepth) +
          (this.model.settings.profile === 'flac' ? ' · 压缩等级 ' + this.model.settings.compression.toString() : '') })
        Blank()
        if (this.model.activeProfile.capability) {
          if (this.model.settings.bitDepth === 24) {
            InfoBadge({ text: '请改为 16 位' })
          } else {
            InfoBadge({ text: this.model.activeProfile.capability === 1 ? '有损 · M4A · VBR' : '有损 · MP3' })
          }
        } else if (this.model.settings.sampleRate || this.model.settings.bitDepth) {
          InfoBadge({ text: '按所选规格处理' })
        } else {
          Caption({ value: this.model.settings.profile === 'alac' ? '16 或 24 位 · 8–192 kHz' : '原规格 · 逐帧校验' })
        }
      }.width('100%')
    }.padding(16).borderRadius(14).backgroundColor($r('app.color.surface')).width('100%')
  }

  @Builder
  converter() {
    Column({ space: 12 }) {
      if (this.model.height < 620) {
        Row({ space: 10 }) {
          this.profile()
          this.audioOptions()
          this.cueButton()
          Blank()
          Action({ label: this.model.settings.output ? folderName(this.model.settings.output).slice(0, 12) : '选择目录', run: () => { this.model.chooseOutput(); }, primary: false, available: !this.model.writing })
        }.width('100%')
      } else {
        this.options()
        OutputFolder({ model: this.model })
      }
      if (this.model.tracks.length) {
        if (this.model.converterBatch.length || this.model.visible.length !== this.model.tracks.length) {
          Row() {
            Caption({ value: this.model.converterBatch.length ?
              '本次拖入 · ' + this.model.visible.length.toString() + ' 首' : '当前列表受音乐库筛选条件限制' })
            Blank()
            Action({ label: '显示全部', run: () => {
              this.model.converterBatch = [];
              this.model.query = '';
              this.model.format = '';
              this.model.albumKey = '';
            } })
          }.width('100%')
        }
        TrackList({ model: this.model, inConverter: true })
      } else {
        EmptyState($r('sys.symbol.waveform'), '选择要转码的音频', '拖入音频或文件夹，选择预设和输出目录。整轨 WAV、FLAC 可与 CUE 一起拖入。')
      }
    }.layoutWeight(1).width('100%')
  }

  build() {
    if (this.editing) {
      AudioOptions({ model: this.model, close: () => { this.editing = false; } })
    } else if (this.model.sheet) {
      CuePage({ model: this.model, sheet: this.model.sheet })
    } else {
      this.converter()
    }
  }
}

@ComponentV2
export struct TasksPage {
  @Require @Param model: Workspace;
  @Local review: boolean = false;

  @Builder
  jobRow(job: Job) {
    Column({ space: 8 }) {
      Row({ space: 10 }) {
        SymbolGlyph(job.state === '已完成' ? $r('sys.symbol.checkmark_circle') : $r('sys.symbol.waveform'))
          .fontSize(20).fontColor([(job.state === '失败' || job.state === '请检查副本') ? $r('app.color.danger') : $r('app.color.accent')])
        Text(job.part?.title ?? job.source.title).fontSize(16).fontWeight(FontWeight.Medium).fontColor($r('app.color.ink'))
          .maxLines(1).textOverflow({ overflow: TextOverflow.Ellipsis }).layoutWeight(1)
        if (!this.model.narrow) {
          Caption({ value: job.title })
        }
        Text(job.state + (job.pending ? '  ' + job.progress.toString() + '%' : ''))
          .fontSize(14).fontColor((job.state === '失败' || job.state === '请检查副本') ? $r('app.color.danger') : $r('app.color.accent'))
        if (job.state === '进行中') {
          Action({ label: '暂停', run: () => this.model.queue.pause(job) })
        } else if (job.state === '已暂停') {
          Action({ label: '继续', run: () => this.model.queue.resume(job), primary: true })
        }
        if (job.pending) {
          Action({ label: '取消', run: () => this.model.queue.cancel(job), primary: false, available: job.state !== '取消中' })
        } else if (job.state !== '已完成') {
          Action({ label: '重试', run: () => this.model.queue.retry(job), primary: false, available: !!this.model.settings.output && this.model.locations.connected(job.source) })
        }
      }.width('100%')
      if (job.pending) {
        Progress({ value: job.progress, total: 100, type: ProgressType.Linear })
          .color($r('app.color.accent')).backgroundColor($r('app.color.track')).width('100%')
      } else {
        Text((job.state === '已完成' ? folderName(job.destination) + '  /  ' : '') + job.message)
          .fontSize(13).fontColor($r('app.color.muted')).maxLines(2).textOverflow({ overflow: TextOverflow.Ellipsis })
      }
    }.padding(16).width('100%').alignItems(HorizontalAlign.Start)
    .backgroundColor($r('app.color.surface')).borderRadius(14)
  }

  build() {
    Column({ space: 12 }) {
      Row({ space: 8 }) {
        Action({ label: '音乐下载', primary: !this.model.showLocal && !this.model.downloads.showQueue, run: () => {
          this.model.showLocal = false;
          this.model.downloads.showQueue = false;
        } })
        Action({ label: '下载队列 ' + this.model.downloads.jobs.length.toString(),
          primary: !this.model.showLocal && this.model.downloads.showQueue, run: () => {
            this.model.showLocal = false;
            this.model.downloads.showQueue = true;
          } })
        Action({ label: '本地任务 ' + this.model.queue.jobs.length.toString(), primary: this.model.showLocal,
          run: () => { this.model.showLocal = true; } })
        Blank()
        if (!this.model.showLocal && !this.model.compact) {
          Action({ label: '搜索 Apple 曲库', run: () => { this.model.localSearch = false; this.model.go(0); } })
        }
      }.width('100%')
      if (!this.model.showLocal) {
        if (this.model.downloads.showQueue) {
          DownloadList({ model: this.model, downloads: this.model.downloads })
        } else {
          DownloadPage({ model: this.model, downloads: this.model.downloads })
        }
      } else if (this.review && this.model.settings.recovery.length) {
        RecoveryView({ model: this.model, close: () => { this.review = false; } })
      } else {
        this.jobs()
      }
    }.width('100%').layoutWeight(1)
  }

  @Builder
  jobs() {
    Column({ space: 14 }) {
      Row({ space: 10 }) {
        Heading({ title: '本地队列' })
        InfoBadge({ text: this.model.queue.jobs.length.toString() + ' 项' })
        Blank()
        if (this.model.queue.jobs.some((item: Job) => !item.pending)) {
          Action({ label: '清除已结束', run: () => this.model.queue.clearFinished() })
        }
        Action({ label: '新建转码', run: () => this.model.go(2), primary: true })
      }.width('100%')
      if (this.model.settings.recovery.length) {
        Row({ space: 10 }) {
          Text('上次有 ' + this.model.settings.recovery.length.toString() + ' 项转码尚未确认完成')
            .fontSize(14).fontColor($r('app.color.ink')).layoutWeight(1)
          Action({ label: '核对任务', run: () => { this.review = true; } })
        }.padding(12).width('100%').borderRadius(12).backgroundColor($r('app.color.tint'))
      }
      if (this.model.settings.journalFailed) {
        Text('无法保存队列进度，意外退出后可能无法恢复。').fontSize(13).fontColor($r('app.color.warn'))
      }
      if (this.model.settings.needsPicker && !this.model.settings.output) {
        Row({ space: 10 }) {
          Text('写入已停止。检查存储设备并重新选择目录后，可按项重试。').fontSize(14)
            .lineHeight(19).fontColor($r('app.color.warn')).layoutWeight(1)
          Action({ label: '重新选择', run: () => { this.model.chooseOutput(); },
            available: !this.model.writing && !this.model.picking })
        }.width('100%').padding(12).backgroundColor($r('app.color.surface')).borderRadius(12)
      }
      if (this.model.queue.jobs.length) {
        List({ space: 10 }) {
          ForEach(this.model.queue.jobs, (job: Job) => {
            ListItem() { this.jobRow(job) }
          }, (job: Job) => job.id.toString())
        }.layoutWeight(1).width('100%')
      } else {
        EmptyState($r('sys.symbol.list_bullet'), '当前队列为空', '转码、标签副本和歌词导出的进度会显示在这里。')
      }
      Row({ space: 10 }) {
        Caption({ value: '已完成的副本会保留在各自的输出目录中。' })
        Blank()
        Action({ label: '查看日志', run: () => { this.model.go(6); this.model.showLog = true; } })
      }.width('100%')
    }.width('100%').layoutWeight(1)
  }
}
