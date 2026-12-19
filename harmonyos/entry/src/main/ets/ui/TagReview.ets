import { Workspace } from '../core/Workspace';
import { FIELD_NAMES } from '../core/Library';
import { Attachment, TrackMatch } from '../core/DropPlan';
import { Action, Caption, Heading, InfoBadge } from './Controls';

@ComponentV2
export struct TagReview {
  @Require @Param model: Workspace;

  @Builder
  batchSelector() {
    if (this.model.matches.batch.rows.length > 1) {
      Select(this.model.matches.batch.rows.map((row: TrackMatch): SelectOption => ({
        value: row.track.folder + ' / ' + row.track.name
      }))).id('matchTrack')
        .value('本批 ' + this.model.matches.batch.rows.length.toString() + ' 首')
        .selected(this.model.matches.batch.rows.findIndex((row: TrackMatch) => row.track === this.model.focus))
        .font({ size: 14 }).fontColor($r('app.color.accent')).backgroundColor($r('app.color.tint'))
        .height(36).attributeModifier(this.model.settings.lightSense ? this.model.settings.materials.select :
          this.model.settings.materials.plainSelect)
        .onSelect((index: number) => {
          const row = this.model.matches.batch.rows[index];
          if (!row || this.model.picking) return;
          this.model.focusOn(row.track);
          if (this.model.focus === row.track) this.model.reviewMatch();
        })
    }
  }

  @Builder
  candidates(label: string, options: Attachment[], lyric: boolean) {
    Row({ space: 16 }) {
      Caption({ value: label })
      Select(options.map((item: Attachment, index: number): SelectOption => ({
        value: (index + 1).toString() + ' · ' + item.name
      }))).id(lyric ? 'matchLyrics' : 'matchPicture')
        .selected(lyric ? this.model.matches.lyricIndex : this.model.matches.pictureIndex)
        .value((options[lyric ? this.model.matches.lyricIndex : this.model.matches.pictureIndex]?.name) ?? '请选择候选')
        .font({ size: 14 }).fontColor($r('app.color.ink')).backgroundColor($r('app.color.raised')).height(34)
        .attributeModifier(this.model.settings.lightSense ? this.model.settings.materials.select :
          this.model.settings.materials.plainSelect)
        .onSelect((index: number) => {
          if (!options[index]) return;
          if (lyric) this.model.matches.lyricIndex = index;
          else this.model.matches.pictureIndex = index;
          this.model.refreshMatch();
        })
    }.width('100%')
  }

  @Builder
  proposed(key: string, value: string, source: string, lines: number) {
    Row({ space: 12 }) {
      Text(key).width(84).fontSize(14).fontColor($r('app.color.muted')).lineHeight(22)
      Text(value).fontSize(15).fontColor($r('app.color.ink')).lineHeight(22)
        .maxLines(lines).textOverflow({ overflow: TextOverflow.Ellipsis }).layoutWeight(1)
        .copyOption(CopyOptions.InApp)
      Text(source).fontSize(13).fontColor($r('app.color.muted')).lineHeight(22)
        .maxLines(2).textOverflow({ overflow: TextOverflow.Ellipsis }).width('31%').textAlign(TextAlign.End)
    }.alignItems(VerticalAlign.Top).width('100%')
  }

  build() {
    Column({ space: 12 }) {
      Row({ space: 12 }) {
        Heading({ title: '本地匹配' })
        this.batchSelector()
        Blank()
        if (!this.model.narrow) {
          Caption({ value: '只补空白字段，保留手动修改' })
        }
      }.width('100%')
      Scroll() {
        Column({ space: 14 }) {
          if ((this.model.matches.row?.lyrics.length ?? 0) > 1) {
            this.candidates('同名歌词', this.model.matches.row?.lyrics ?? [], true)
          }
          if ((this.model.matches.row?.pictures.length ?? 0) > 1) {
            this.candidates('同名封面', this.model.matches.row?.pictures ?? [], false)
          }
          if (this.model.matches.busy) {
            Caption({ value: '正在核对本地文件…' })
          } else {
            ForEach(this.model.matches.result.notes, (note: string) => {
              Text(note).fontColor($r('app.color.accent')).fontSize(14).lineHeight(21)
            }, (note: string) => note)
            if (!this.model.matches.result.count && !this.model.matches.picture) {
              Caption({ value: '没有可补的空白字段，可拖入同名歌词或封面继续匹配。' })
            }
            ForEach(this.model.matches.result.values, (value: string, i: number) => {
              if (value) {
                this.proposed(FIELD_NAMES[i], value, this.model.matches.result.sources[i], i === 8 ? 5 : 2)
              }
            }, (value: string, i: number) => i.toString() + value.slice(0, 128))
            if (this.model.matches.picture) {
              this.proposed('专辑封面', this.model.matches.picture.name, '拖入图片', 2)
            }
          }
        }.padding(18).width('100%').alignItems(HorizontalAlign.Start).borderRadius(14)
        .backgroundColor($r('app.color.surface'))
      }.layoutWeight(1).width('100%').align(Alignment.TopStart)
      Row({ space: 10 }) {
        if (!this.model.writable) {
          InfoBadge({ text: '音频只读' })
        } else if (!this.model.narrow) {
          Caption({ value: '采用后仍可编辑，预览确认后再另存副本' })
        }
        Blank()
        Action({ label: '返回编辑', run: () => this.model.matches.close(), available: !this.model.picking })
        Action({ label: '采用到编辑稿', run: () => { this.model.applyMatch(); }, primary: true,
          available: this.model.writable && !this.model.picking && !this.model.matches.busy &&
            (!!this.model.matches.picture || !!this.model.matches.result.count) })
      }.width('100%')
    }.width('100%').layoutWeight(1)
  }
}
