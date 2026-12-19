import { Workspace } from '../core/Workspace';
import { fileSize, Track } from '../core/Library';
import { ArchiveItem, DuplicateSet } from '../core/Organize';
import { filePath, folderName } from '../adapters/Files';
import { Action, Caption, EmptyState, Heading, InfoBadge } from './Controls';

@ComponentV2
export struct OrganizerPage {
  @Require @Param model: Workspace;

  @Builder
  archiveRow(entry: RepeatItem<ArchiveItem>) {
    Column({ space: 7 }) {
      Row({ space: 12 }) {
        Text(entry.item.track.name).fontSize(14).fontColor($r('app.color.muted')).layoutWeight(1)
          .maxLines(1).textOverflow({ overflow: TextOverflow.Ellipsis })
        if (entry.item.reason) {
          InfoBadge({ text: '跳过 · ' + entry.item.reason })
        } else {
          Caption({ value: fileSize(entry.item.track.info.size) })
        }
      }.width('100%')
      Text(entry.item.relative).fontSize(15).fontWeight(FontWeight.Medium)
        .fontColor(entry.item.reason ? $r('app.color.muted') : $r('app.color.ink'))
        .width('100%').copyOption(CopyOptions.InApp)
    }.padding(14).width('100%').backgroundColor($r('app.color.surface')).borderRadius(12)
  }

  @Builder
  preview() {
    Row({ space: 10 }) {
      Heading({ title: '归档预览' })
      InfoBadge({ text: '可复制 ' + this.model.organizer.ready.length.toString() + ' 首' })
      Blank()
      if (this.model.settings.output && !this.model.narrow) {
        Caption({ value: folderName(this.model.settings.output).slice(0, 24) })
      }
      Action({ label: this.model.settings.output ? '更换目录' : '选择归档目录', run: () => {
        this.model.previewArchive(true);
      }, available: !this.model.picking && !this.model.queue.current })
    }.width('100%')
    List({ space: 9 }) {
      Repeat<ArchiveItem>(this.model.organizer.plan)
        .each((entry: RepeatItem<ArchiveItem>) => {
          ListItem() { this.archiveRow(entry) }
        })
        .key((entry: ArchiveItem) => entry.track.uri + '|' + entry.reason)
        .virtualScroll()
    }.width('100%').layoutWeight(1)
    Row({ space: 14 }) {
      Text('仅复制音频。保留原件与独立歌词，跳过冲突。').fontSize(13)
        .fontColor($r('app.color.muted')).lineHeight(19).layoutWeight(1)
      Action({ label: '开始归档', primary: true, run: () => this.model.archive(),
        available: !!this.model.settings.output && !this.model.picking && this.model.organizer.ready.length > 0 &&
          this.model.settings.output === this.model.organizer.output &&
          this.model.settings.outputKey === this.model.organizer.key })
    }.width('100%')
  }

  @Builder
  duplicates() {
    Row({ space: 10 }) {
      Heading({ title: '相同文件' })
      InfoBadge({ text: this.model.organizer.matches.length.toString() + ' 组' })
      Blank()
      Caption({ value: '已比对 ' + this.model.organizer.scanned.toString() + ' 首' +
        (this.model.organizer.skipped ? ' · 跳过 ' + this.model.organizer.skipped.toString() : '') })
      Action({ label: '重新检查', run: () => this.model.organizer.duplicates(this.model.selectedTracks) })
    }.width('100%')
    if (!this.model.organizer.matches.length) {
      EmptyState($r('sys.symbol.checkmark_circle'), '未发现相同文件',
        '先比较文件大小，再核对同大小文件的 SHA-256。标签或编码不同的版本会被区分。')
    } else {
      List({ space: 10 }) {
        ForEach(this.model.organizer.matches, (group: DuplicateSet, index: number) => {
          ListItem() {
            Column({ space: 9 }) {
              Row({ space: 10 }) {
                InfoBadge({ text: '第 ' + (index + 1).toString() + ' 组' })
                Heading({ title: group.tracks.length.toString() + ' 个相同文件' })
                Blank()
                Caption({ value: '每份 ' + fileSize(group.tracks[0].info.size) })
              }.width('100%')
              ForEach(group.tracks, (track: Track) => {
                Divider().color($r('app.color.line'))
                Row({ space: 12 }) {
                  Column({ space: 4 }) {
                    Text(track.name).fontSize(15).fontColor($r('app.color.ink')).maxLines(2)
                    Text(filePath(track.uri)).fontSize(13).fontColor($r('app.color.muted'))
                      .copyOption(CopyOptions.InApp).lineHeight(19)
                  }.layoutWeight(1).alignItems(HorizontalAlign.Start)
                  Action({ label: '查看标签', run: () => {
                    this.model.focusOn(track);
                    this.model.go(3);
                  } })
                }.width('100%')
              }, (track: Track) => track.uri)
            }.width('100%').padding(15).backgroundColor($r('app.color.surface')).borderRadius(14)
          }
        }, (group: DuplicateSet) => group.tracks[0].uri)
      }.width('100%').layoutWeight(1)
      Caption({ value: '仅列出大小和 SHA-256 均相同的文件，不会自动删除。' })
    }
  }

  build() {
    Column({ space: 13 }) {
      Row({ space: 9 }) {
        Action({ label: this.model.organizer.busy ? '停止并返回' : '返回音乐库',
          run: () => this.model.organizer.reset() })
        Blank()
        if (!this.model.narrow) {
          Caption({ value: '已选 ' + this.model.selectedTracks.length.toString() + ' 首' })
        }
        Action({ label: '文件归档', primary: this.model.organizer.view === 1,
          run: () => { if (this.model.organizer.view !== 1) this.model.previewArchive(); } })
        Action({ label: '检查重复', primary: this.model.organizer.view === 2, run: () => {
          if (this.model.organizer.view !== 2) this.model.organizer.duplicates(this.model.selectedTracks);
        } })
      }.width('100%')
      if (this.model.organizer.busy) {
        Column({ space: 15 }) {
          Heading({ title: this.model.organizer.view === 1 ? '检查归档目标' : '比对文件内容' })
          Progress({ value: this.model.organizer.scanned, total: Math.max(1, this.model.organizer.total),
            type: ProgressType.Linear }).color($r('app.color.accent')).width('60%')
          Caption({ value: this.model.organizer.scanned.toString() + ' / ' + this.model.organizer.total.toString() })
        }.layoutWeight(1).justifyContent(FlexAlign.Center)
      } else if (this.model.organizer.view === 1) {
        this.preview()
      } else {
        this.duplicates()
      }
    }.width('100%').layoutWeight(1)
  }
}
