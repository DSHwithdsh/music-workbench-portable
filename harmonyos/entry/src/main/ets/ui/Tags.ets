import { TagReview } from './TagReview';
import { Workspace } from '../core/Workspace';
import { FIELD_NAMES, fileSize, quality, transcodeStem } from '../core/Library';
import { folderName } from '../adapters/Files';
import { Action, Caption, EmptyState, Heading, IconAction, InfoBadge } from './Controls';

@ComponentV2
struct TagField {
  @Require @Param model: Workspace;
  @Require @Param slot: number;

  @Computed get multiple(): boolean {
    return (this.model.focus?.info.fields[this.slot].length ?? 0) > 1;
  }

  build() {
    Column({ space: 5 }) {
      Row({ space: 8 }) {
        Text(FIELD_NAMES[this.slot]).fontSize(13).fontColor($r('app.color.muted'))
        if (this.multiple) {
          Text('多值 · 已保护').fontSize(12).fontColor($r('app.color.accent'))
        } else if (this.model.changes.includes(this.slot)) {
          Text('已修改').fontSize(12).fontColor($r('app.color.accent'))
        }
      }.width('100%')
      if (this.model.writable && !this.multiple) {
        TextInput({ text: this.model.drafts[this.slot], placeholder: '留空保留原值' })
          .allowDrop(this.model.inputDropTypes)
          .onDragMove((event: DragEvent) => { this.model.hover(event); })
          .onDragLeave(() => { this.model.dragging = false; })
          .onDrop((event: DragEvent) => { this.model.drop(event, true); })
          .caretColor($r('app.color.accent')).selectedBackgroundColor($r('app.color.tint'))
          .id('tag' + this.slot.toString()).height(38).borderRadius(9)
          .fontSize(15).fontColor($r('app.color.ink')).backgroundColor($r('app.color.raised'))
          .maxLength(1024).accessibilityText(FIELD_NAMES[this.slot])
          .onChange((text: string) => this.model.draft(this.slot, text))
      } else {
        Text(this.model.focus?.field(this.slot) || '未填写')
          .fontSize(15).fontColor($r('app.color.ink')).lineHeight(20)
          .padding({ left: 12, right: 12, top: 8, bottom: 8 }).constraintSize({ minHeight: 38 })
          .width('100%').backgroundColor($r('app.color.raised')).borderRadius(9)
          .copyOption(CopyOptions.InApp)
      }
    }.alignItems(HorizontalAlign.Start).layoutWeight(1)
  }
}

@ComponentV2
export struct TagsPage {
  @Require @Param model: Workspace;

  @Builder
  trackInfo() {
    Row({ space: 14 }) {
      if (this.model.picture) {
        Image(this.model.picture.preview).width(68).height(68).objectFit(ImageFit.Contain).borderRadius(10)
      } else if (this.model.cover) {
        Image(this.model.cover).width(68).height(68).objectFit(ImageFit.Contain).borderRadius(10)
      } else {
        Stack() {
          SymbolGlyph($r('sys.symbol.music')).fontSize(27).fontColor([$r('app.color.accent')])
        }.height(68).width(68).backgroundColor($r('app.color.tint')).borderRadius(10)
      }
      Column({ space: 5 }) {
        Text(this.model.focus?.title ?? '').fontWeight(FontWeight.Medium).fontSize(18)
          .fontColor($r('app.color.ink')).maxLines(1).textOverflow({ overflow: TextOverflow.Ellipsis })
        Caption({ value: (this.model.focus?.spec ?? '') + ' · ' + fileSize(this.model.focus?.info.size ?? 0) })
        Caption({ value: this.model.focus?.name ?? '' })
      }.layoutWeight(1).alignItems(HorizontalAlign.Start)
      if (this.model.picture) {
        InfoBadge({ text: '新封面 · ' + this.model.picture.ref.size })
      } else if (!this.model.compact && this.model.focus) {
        InfoBadge({ text: quality(this.model.focus.info) })
        if (this.model.focus.info.covers > 0) {
          InfoBadge({ text: '保留封面 × ' + this.model.focus.info.covers.toString() })
        }
      }
      Row({ space: 4 }) {
        IconAction({ icon: $r('sys.symbol.backward_end_fill'), label: '上一首的标签',
          run: () => this.model.step(-1, false), available: this.model.tracks.length > 1 })
        IconAction({ icon: $r('sys.symbol.forward_end_fill'), label: '下一首的标签',
          run: () => this.model.step(1, false), available: this.model.tracks.length > 1 })
      }
    }.padding(14).width('100%').borderRadius(14).backgroundColor($r('app.color.surface'))
  }

  @Builder
  editorTabs() {
    Row({ space: 9 }) {
      Action({ label: '基础标签', run: () => { this.model.lyricTab = false; }, primary: !this.model.lyricTab })
      Action({ label: '歌词', run: () => { this.model.lyricTab = true; }, primary: this.model.lyricTab })
      Action({ label: '本地匹配', run: () => this.model.reviewMatch(), available: !this.model.picking })
      if (this.model.writable && this.model.focus?.info.covers === 0) {
        Action({ label: this.model.picture ? '撤下新图' : '添加封面', run: () => {
          if (this.model.picture) this.model.clearPicture();
          else this.model.addPicture();
        }, available: !this.model.picking })
      }
      Blank()
      if (!this.model.writable) {
        InfoBadge({ text: '音频只读' })
      } else if (this.model.changeCount) {
        Caption({ value: this.model.dirty ? '修改 ' + this.model.changeCount.toString() + ' 项' : '已另存 · 原件保留' })
      } else if (!this.model.narrow) {
        Caption({ value: '只写入副本，留空保留原值' })
      }
      if (this.model.changeCount) {
        Action({ label: '还原', run: () => { this.model.confirmReset = true; } })
      }
    }.width('100%')
  }

  @Builder
  fieldPair(first: number, second: number) {
    Row({ space: 18 }) {
      TagField({ slot: first, model: this.model })
      TagField({ slot: second, model: this.model })
    }.width('100%').alignItems(VerticalAlign.Top)
  }

  @Builder
  fields() {
    Scroll() {
      Column({ space: 14 }) {
        this.fieldPair(0, 1)
        this.fieldPair(2, 3)
        this.fieldPair(4, 5)
        this.fieldPair(6, 7)
      }.width('100%').padding(18).borderRadius(14).backgroundColor($r('app.color.surface'))
    }.width('100%').layoutWeight(1).align(Alignment.TopStart)
  }

  @Computed get lyricProtected(): boolean {
    return (this.model.focus?.info.fields[8].length ?? 0) > 1;
  }

  @Builder
  lyricsPanel() {
    Column({ space: 10 }) {
      Row({ space: 8 }) {
        if (!this.model.narrow) {
          Heading({ title: this.lyricProtected ? '多值歌词已保护' : '歌词编辑稿' })
        }
        Blank()
        if (!this.lyricProtected) {
          Action({ label: '载入 LRC / TTML', run: () => { this.model.lyricsFile(); }, available: !this.model.picking })
          Action({ label: '提前 0.1 秒', run: () => this.model.shiftLyrics(-100), available: !!this.model.lyrics })
          Action({ label: '延后 0.1 秒', run: () => this.model.shiftLyrics(100), available: !!this.model.lyrics })
        }
      }.width('100%')
      TextArea({ text: this.model.drafts[8], placeholder: '输入歌词，或从本地载入 UTF-8 歌词文件' })
        .allowDrop(this.model.inputDropTypes)
        .onDragMove((event: DragEvent) => { this.model.hover(event); })
        .onDragLeave(() => { this.model.dragging = false; })
        .onDrop((event: DragEvent) => { this.model.drop(event, true); })
        .caretColor($r('app.color.accent')).selectedBackgroundColor($r('app.color.tint'))
        .id('lyricText').width('100%').layoutWeight(1).borderRadius(10)
        .fontColor($r('app.color.ink')).fontSize(15).lineHeight(26).backgroundColor($r('app.color.raised'))
        .enabled(!this.lyricProtected).onChange((text: string) => this.model.draft(8, text))
    }.width('100%').layoutWeight(1).backgroundColor($r('app.color.surface')).padding(16).borderRadius(14)
  }

  @Builder
  previewChanges() {
    Column({ space: 14 }) {
      Row({ space: 8 }) {
        Heading({ title: '写入预览' })
        InfoBadge({ text: this.model.changeCount.toString() + ' 项修改' })
        Blank()
        Caption({ value: '同名自动编号' })
      }.width('100%')
      Text('新文件  /  ' + this.outputName).fontSize(14).fontColor($r('app.color.accent')).maxLines(2)
      List({ space: 12 }) {
        if (this.model.picture) {
          ListItem() {
            Row({ space: 12 }) {
              Image(this.model.picture.preview).width(76).height(76).objectFit(ImageFit.Contain).borderRadius(9)
              Column({ space: 6 }) {
                Heading({ title: '添加专辑封面' })
                Caption({ value: this.model.picture.ref.size + ' · 保留图片原始数据' })
              }.alignItems(HorizontalAlign.Start)
            }.width('100%')
          }
        }
        ForEach(this.model.changes, (i: number) => {
          ListItem() {
            Column({ space: 6 }) {
              Divider().color($r('app.color.line')).margin({ bottom: 6 })
              Text(FIELD_NAMES[i]).fontSize(13).fontColor($r('app.color.muted'))
              Text('原值    ' + (this.model.focus?.field(i) || '未填写')).fontSize(14)
                .lineHeight(22).fontColor($r('app.color.muted')).width('100%')
              Text('写入    ' + this.model.drafts[i].trim()).fontSize(15).lineHeight(22)
                .fontColor($r('app.color.ink')).width('100%')
            }.width('100%').alignItems(HorizontalAlign.Start)
          }
        }, (i: number) => i.toString())
      }.width('100%').layoutWeight(1)
    }.width('100%').layoutWeight(1).padding(18).backgroundColor($r('app.color.surface')).borderRadius(14)
    .alignItems(HorizontalAlign.Start)
  }

  @Computed get outputName(): string {
    const track = this.model.focus;
    if (!track) return '';
    return transcodeStem(this.model.drafts[0].trim() || track.field(0), track.name) + '.' +
      track.tagSuffix;
  }

  @Builder
  footer() {
    Row({ space: 10 }) {
      Action({ label: this.model.settings.output ? '输出到 ' + folderName(this.model.settings.output).slice(0, 12) :
        '选择输出目录', run: () => { this.model.chooseOutput(); },
        available: !this.model.queue.current && !this.model.picking })
      Blank()
      if (this.model.preview) {
        Action({ label: '返回编辑', run: () => { this.model.preview = false; } })
        Action({ label: '写入副本', run: () => this.model.saveCopy(false), primary: true,
          available: !!this.model.settings.output && !this.model.picking && this.model.writable })
      } else {
        if (this.model.lyricTab && this.model.focus?.info.stamp) {
          Action({ label: '导出 LRC', run: () => this.model.saveCopy(true),
            available: !!this.model.lyrics.trim() && !!this.model.settings.output && !this.lyricProtected })
        }
        if (this.model.writable) {
          Action({ label: '预览修改', run: () => { this.model.preview = true; }, primary: true,
            available: !!this.model.changeCount })
        } else if (!this.model.lyricTab && !this.model.narrow) {
          Caption({ value: '支持 WAV、FLAC、MP3 和音频 M4A 副本' })
        }
      }
    }.width('100%')
  }

  build() {
    Column({ space: 12 }) {
      if (this.model.focus) {
        if (this.model.height > 595) {
          this.trackInfo()
        } else {
          Row() {
            Text(this.model.focus.title).fontSize(16).fontColor($r('app.color.ink')).maxLines(1).layoutWeight(1)
            Caption({ value: this.model.focus.spec })
          }.width('100%')
        }
        if (this.model.matches.reviewing) {
          TagReview({ model: this.model })
        } else if (this.model.preview) {
          this.previewChanges()
        } else {
          this.editorTabs()
          if (this.model.lyricTab) {
            this.lyricsPanel()
          } else {
            this.fields()
          }
        }
        if (!this.model.matches.reviewing) {
          this.footer()
        }
      } else {
        EmptyState($r('sys.symbol.label'), '选择一首歌查看标签', '拖入音频或文件夹，可同时匹配同名 LRC、TTML 及 PNG、JPEG 封面。')
      }
    }.width('100%').layoutWeight(1)
  }
}
