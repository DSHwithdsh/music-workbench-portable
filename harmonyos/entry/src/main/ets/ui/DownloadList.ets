import { Workspace } from '../core/Workspace';
import { Downloads } from '../adapters/Downloads';
import { DownloadJob } from '../adapters/DownloadJob';
import { Product } from '../adapters/DownloadFile';
import { folderName } from '../adapters/Files';
import { fileSize } from '../core/Library';
import { Action, Caption, Heading, InfoBadge, EmptyState } from './Controls';

@ComponentV2
struct TaskLine {
  @Require @Param model: Workspace;
  @Require @Param job: DownloadJob;

  build() {
    Column({ space: 9 }) {
      Row({ space: 10 }) {
        Column({ space: 6 }) {
          Text(this.job.file.title).fontColor($r('app.color.ink')).fontSize(16).fontWeight(FontWeight.Medium)
            .maxLines(1).textOverflow({ overflow: TextOverflow.Ellipsis })
          Caption({ value: this.job.title + (this.job.file.artist ? ' · ' + this.job.file.artist : '') })
        }.layoutWeight(1).alignItems(HorizontalAlign.Start)
        Text(this.job.state + (this.job.pending ? '  ' + this.job.progress.toString() + '%' : ''))
          .fontSize(14).fontWeight(FontWeight.Medium).fontColor(this.job.canRetry || !this.job.clean ?
          $r('app.color.danger') : $r('app.color.accent')).id('dlState' + this.job.id.toString())
        if (this.job.pausable) {
          Action({ label: '暂停', run: () => this.job.pause() })
        } else if (this.job.state === '已暂停') {
          Action({ label: '继续', primary: true, run: () => this.job.resume() })
        }
        if (this.job.canRetry) {
          Action({ label: this.job.state === '待确认' ? '确认结果' : '重试', primary: true,
            run: () => this.model.downloads.retry(this.job), available: !!this.model.settings.output })
        }
        if (this.job.remaining) {
          Action({ label: '取消', available: this.job.state !== '取消中' && this.job.state !== '确认结果',
            run: () => { this.model.downloads.cancel(this.job); } })
        } else if (this.job.products.length) {
          Action({ label: '加入音乐库', available: !this.model.scanning && !this.model.picking,
            run: () => { this.model.importJob(this.job); } })
        }
      }.width('100%')
      if (this.job.pending) {
        Progress({ value: this.job.progress, total: 100, type: ProgressType.Linear }).width('100%')
          .color($r('app.color.accent')).backgroundColor($r('app.color.track'))
      }
      if (this.job.products.length) {
        Text(folderName(this.job.output.destination) + '  /  ' +
          this.job.products.map((item: Product) => item.name).join('、'))
          .fontSize(14).lineHeight(20).fontColor($r('app.color.muted')).maxLines(3)
          .textOverflow({ overflow: TextOverflow.Ellipsis })
      }
      if (this.job.message || this.job.pending || this.job.canRetry) {
        Row({ space: 10 }) {
          Text(this.job.message).fontSize(14).lineHeight(20).layoutWeight(1)
            .fontColor(this.job.canRetry || !this.job.clean ? $r('app.color.danger') : $r('app.color.muted'))
          if (this.job.bytes || this.job.pending) {
            Caption({ value: fileSize(this.job.bytes) + ' / ' + fileSize(this.job.file.bytes) })
          }
        }.width('100%')
      }
    }.alignItems(HorizontalAlign.Start).width('100%').padding(16).borderRadius(14).backgroundColor($r('app.color.surface'))
  }
}

@ComponentV2
export struct DownloadList {
  @Require @Param model: Workspace;
  @Require @Param downloads: Downloads;

  build() {
    Column({ space: 12 }) {
      Row({ space: 10 }) {
        InfoBadge({ text: '完成 ' + this.downloads.done.toString() + ' / ' + this.downloads.jobs.length.toString() })
        Blank()
        if (this.downloads.done > 1 && !this.downloads.unfinished) {
          Action({ label: '全部加入音乐库', available: !this.model.picking && !this.model.scanning,
            run: () => { this.model.importJob(); } })
        }
        if (this.downloads.retryable) {
          Action({ label: '重试失败项', run: () => this.downloads.retry(), primary: true,
            available: !this.downloads.actions && !!this.model.settings.output })
        }
        if (this.downloads.jobs.some((j: DownloadJob) => j.removable)) {
          Action({ label: '清除已结束', available: !this.model.picking, run: () => this.downloads.clearFinished() })
        }
        Action({ label: '查看日志', run: () => { this.model.go(6); this.model.showLog = true; } })
      }.width('100%')
      if (this.downloads.message && this.downloads.failure) {
        Text(this.downloads.message).fontSize(14).fontColor($r('app.color.danger')).width('100%')
      }
      if (this.model.settings.needsPicker && !this.model.settings.output) {
        Row({ space: 10 }) {
          Text('请检查存储设备，重新选择原目录后再重试。').fontColor($r('app.color.warn')).fontSize(14).layoutWeight(1)
          Action({ label: '重新选择', run: () => { this.model.chooseOutput(); },
            available: !this.model.writing && !this.model.picking })
        }.width('100%')
      }
      if (this.downloads.jobs.length) {
        List({ space: 10 }) {
          ForEach(this.downloads.jobs, (item: DownloadJob) => {
            ListItem() { TaskLine({ model: this.model, job: item }) }
          }, (item: DownloadJob) => item.id.toString())
        }.width('100%').layoutWeight(1)
      } else {
        EmptyState($r('sys.symbol.arrow_down_circle'), '还没有下载任务', '选择歌曲并开始下载后，这里会显示每首歌的进度。')
      }
    }.width('100%').layoutWeight(1)
  }
}
