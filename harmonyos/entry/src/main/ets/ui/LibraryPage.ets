import { ShareSong } from './ShareSong';
import { Lifecycle } from '../adapters/Lifecycle';
import { OrganizerPage } from './OrganizerPage';
import { Workspace } from '../core/Workspace';
import { Track, Album, duration } from '../core/Library';
import { Action, EmptyState, IconAction, Caption } from './Controls';

@ComponentV2
export struct TrackList {
  @Require @Param model: Workspace;
  @Param inConverter: boolean = false;
  private listScroller: Scroller = new Scroller();

  @Monitor('model.importNumber')
  revealImport(): void {
    const focus = this.model.focus;
    const index = this.model.visible.findIndex((row: Track) => row === focus);
    if (index >= 0 && this.model.visible.length) this.listScroller.scrollToIndex(index, false, ScrollAlign.START);
  }

  // Repeat rebinds the entry when recycling a row. Read entry.item inside each UI
  // expression and event, so visible labels and actions refer to the same current file.
  @Builder
  row(entry: RepeatItem<Track>) {
    Row({ space: 10 }) {
      Checkbox().select(this.model.selectedUris.has(entry.item.uri)).width(17).height(17)
        .margin({ left: 5, right: 5 }).selectedColor($r('app.color.accent'))
        .accessibilityText('选择 ' + entry.item.title)
        .onChange((checked: boolean) => {
          if (this.model.selectedUris.has(entry.item.uri) !== checked) this.model.toggle(entry.item);
        })
      Column({ space: 4 }) {
        Text(entry.item.title).fontSize(15).fontColor(this.model.focus?.uri === entry.item.uri ?
          $r('app.color.accent') : $r('app.color.ink')).fontWeight(FontWeight.Medium)
          .maxLines(1).textOverflow({ overflow: TextOverflow.Ellipsis })
        if (this.inConverter && !this.model.activeProfile.accepts(entry.item.info, this.model.settings.sampleRate,
          this.model.settings.bitDepth)) {
          Text((entry.item.info.format === 'AAC' || entry.item.info.format === 'MP3') ? '跳过 · 有损来源' :
            (entry.item.info.format === this.model.settings.profile.toUpperCase() ? '跳过 · 相同规格' :
            (this.model.activeProfile.capability ? '需 16 位 · 44.1 或 48 kHz' : '跳过 · 规格不支持')))
            .fontSize(13).fontColor($r('app.color.warn')).maxLines(1).textOverflow({ overflow: TextOverflow.Ellipsis })
        } else {
          Caption({ value: (entry.item.temporary ? '临时 · ' : '') + entry.item.artist })
        }
      }.layoutWeight(1).alignItems(HorizontalAlign.Start)
      if (!this.model.narrow) {
        Text(entry.item.album).fontSize(14).fontColor($r('app.color.muted')).width('19%')
          .maxLines(1).textOverflow({ overflow: TextOverflow.Ellipsis })
      }
      Column({ space: 3 }) {
        Text(entry.item.info.format).fontSize(13).fontColor($r('app.color.ink')).fontWeight(FontWeight.Medium)
        Caption({ value: (entry.item.info.sampleRate / 1000).toString() + ' kHz' +
          (entry.item.info.bits && !this.model.narrow ? ' · ' + entry.item.info.bits.toString() + ' bit' : '') })
      }.alignItems(HorizontalAlign.Start).width(this.model.narrow ? 72 : 126)
      Text(duration(entry.item.info.durationMs)).width(48).fontColor($r('app.color.muted')).fontSize(13)
      IconAction({ icon: this.model.playback.track?.uri === entry.item.uri && this.model.playback.state === 'playing' ?
        $r('sys.symbol.pause_fill') : $r('sys.symbol.play_fill'), label: '试听 ' + entry.item.title, run: () => {
          this.model.focusOn(entry.item);
          if (!this.model.confirmFocus) this.model.play(entry.item);
        } })
    }.height(60).width('100%').padding({ left: 12, right: 12 })
    .borderRadius(10).hoverEffect(HoverEffect.Auto)
    .backgroundColor(this.model.focus?.uri === entry.item.uri ? $r('app.color.tint') : Color.Transparent)
    .onClick(() => this.model.focusOn(entry.item))
    .gesture(TapGesture({ count: 2 }).onAction(() => {
      this.model.focusOn(entry.item);
      if (!this.model.confirmFocus) this.model.play(entry.item);
    }))
  }

  build() {
    Column() {
      Row({ space: 10 }) {
        Checkbox().width(17).height(17).margin({ left: 5, right: 5 }).selectedColor($r('app.color.accent'))
          .accessibilityText('全选当前列表')
          .select(this.model.visible.length > 0 && this.model.visible.every((t: Track) =>
            this.model.selectedUris.has(t.uri)))
          .onChange((checked: boolean) => {
            if (checked !== this.model.visible.every((t: Track) => this.model.selectedUris.has(t.uri))) {
              this.model.selectVisible();
            }
          })
        Text('曲目 / 艺术家').fontSize(13).fontColor($r('app.color.muted')).layoutWeight(1)
        if (!this.model.narrow) {
          Text('专辑').fontSize(13).fontColor($r('app.color.muted')).width('19%')
        }
        Text('格式').fontSize(13).fontColor($r('app.color.muted')).width(this.model.narrow ? 72 : 126)
        Text('时长').fontSize(13).fontColor($r('app.color.muted')).width(48)
        Blank().width(34)
      }.padding({ left: 12, right: 12 }).height(42).width('100%')
      Divider().color($r('app.color.line'))
      List({ space: 2, scroller: this.listScroller }) {
        Repeat<Track>(this.model.visible)
          .each((item: RepeatItem<Track>) => {
            ListItem() {
              this.row(item)
            }
          })
          .key((item: Track) => item.uri + item.info.stamp)
          .virtualScroll()
      }.layoutWeight(1).width('100%').padding({ top: 5, bottom: 5 })
      .scrollBar(BarState.Auto).edgeEffect(EdgeEffect.None)
      Divider().color($r('app.color.line'))
      Row({ space: 12 }) {
        Caption({ value: '已选 ' + this.model.selectedTracks.length.toString() + ' / ' + this.model.visible.length.toString() + ' 首' })
        Blank()
        if (!this.inConverter) {
          if (this.model.sharing.panel || (this.model.sharing.knock && Lifecycle.main)) {
            ShareSong({ model: this.model })
          }
          Action({ label: '整理', run: () => { this.model.previewArchive(); },
            available: this.model.selectedTracks.length > 0 && !this.model.scanning && !this.model.picking })
          Action({ label: '查看标签', run: () => this.model.go(3), primary: false, available: !!this.model.focus })
          Action({ label: '本地转码', run: () => {
            if (!this.model.toConvert.length && this.model.selectedTracks.every((t: Track) => t.info.format === 'FLAC')) {
              this.model.settings.profile = 'wav';
            } else if (!this.model.toConvert.length && this.model.selectedTracks.every((t: Track) => t.info.format === 'WAV')) {
              this.model.settings.profile = 'flac';
            }
            this.model.go(2);
          }, primary: true, available: this.model.selectedTracks.length > 0 })
        } else {
          if (!this.model.narrow) {
            Caption({ value: '符合预设 ' + this.model.toConvert.length.toString() + ' 首' })
          }
          Action({ label: this.model.narrow ? '转码 ' + this.model.toConvert.length.toString() + ' 首' : '开始转码', run: () => this.model.convert(), primary: true, available: this.model.toConvert.length > 0 &&
            !!this.model.settings.output && !this.model.scanning })
        }
      }.height(56).width('100%').padding({ left: 14, right: 12 })
    }.layoutWeight(1).width('100%').backgroundColor($r('app.color.surface')).borderRadius(14)
    .padding({ left: 6, right: 6 })
  }
}

@ComponentV2
export struct LibraryPage {
  @Require @Param model: Workspace;
  private sorts: string[] = ['导入顺序', '曲目名称', '专辑与曲序', '时长优先'];

  @Builder
  albumRow(item: Album) {
    Button({ type: ButtonType.Normal }) {
      Row({ space: 14 }) {
        Stack() {
          SymbolGlyph($r('sys.symbol.music_note_list')).fontSize(24).fontColor([$r('app.color.accent')])
        }.width(46).height(46).backgroundColor($r('app.color.tint')).borderRadius(10)
        Column({ space: 5 }) {
          Text(item.name).fontSize(16).fontWeight(FontWeight.Medium).fontColor($r('app.color.ink')).maxLines(1)
          Caption({ value: item.artist })
        }.alignItems(HorizontalAlign.Start).layoutWeight(1)
        Caption({ value: item.count.toString() + ' 首' })
        SymbolGlyph($r('sys.symbol.chevron_right')).fontSize(16).fontColor([$r('app.color.muted')])
      }.width('100%')
    }.height(74).width('100%').padding({ left: 16, right: 16 }).backgroundColor($r('app.color.surface'))
    .borderRadius(12).onClick(() => {
      this.model.albumKey = item.key;
      this.model.sort = 2;
      this.model.byAlbum = false;
    })
  }

  build() {
    if (this.model.organizer.view > 0) {
      OrganizerPage({ model: this.model })
    } else {
      this.library()
    }
  }

  @Builder
  library() {
    Column({ space: 14 }) {
      if (this.model.tracks.length) {
        Row({ space: 10 }) {
          Search({ value: this.model.query, placeholder: '搜索曲目、艺术家或专辑' })
            .allowDrop(this.model.inputDropTypes)
            .onDragMove((event: DragEvent) => { this.model.hover(event); })
            .onDragLeave(() => { this.model.dragging = false; })
            .onDrop((event: DragEvent) => { this.model.drop(event, true); })
            .caretStyle({ color: $r('app.color.accent') }).selectedBackgroundColor($r('app.color.tint'))
            .id('librarySearch').layoutWeight(1).height(38).borderRadius(10)
            .fontColor($r('app.color.ink')).backgroundColor($r('app.color.surface'))
            .onChange((text: string) => { this.model.query = text; })
          Select(this.model.formats.map((item: string): SelectOption => ({ value: item || '全部格式' })))
            .value(this.model.format || '全部格式').font({ size: 14 }).fontColor($r('app.color.ink'))
            .backgroundColor($r('app.color.surface')).height(38)
            .attributeModifier(this.model.settings.lightSense ? this.model.settings.materials.select :
              this.model.settings.materials.plainSelect)
            .onSelect((index: number) => { this.model.format = this.model.formats[index]; })
          if (!this.model.narrow && !this.model.byAlbum) {
            Select(this.sorts.map((item: string): SelectOption => ({ value: item })))
              .value(this.sorts[this.model.sort]).font({ size: 14 }).fontColor($r('app.color.ink'))
              .backgroundColor($r('app.color.surface')).height(38)
              .attributeModifier(this.model.settings.lightSense ? this.model.settings.materials.select :
                this.model.settings.materials.plainSelect)
              .onSelect((index: number) => { this.model.sort = index; })
          }
          Action({ label: this.model.byAlbum ? '全部曲目' : (this.model.albumKey ? '返回专辑' : '按专辑'), run: () => {
            this.model.albumKey = '';
            this.model.byAlbum = !this.model.byAlbum;
          } })
        }.width('100%')
      }
      if (!this.model.tracks.length) {
        EmptyState($r('sys.symbol.music_note_list'), '从本地音乐开始', '将音频文件拖到窗口，或选择文件夹扫描。支持 WAV、FLAC、MP3、AAC、ALAC 等格式。')
      } else if (this.model.byAlbum) {
        List({ space: 8 }) {
          ForEach(this.model.albumList, (album: Album) => {
            ListItem() { this.albumRow(album) }
          }, (album: Album) => album.key)
        }.layoutWeight(1).width('100%')
      } else if (this.model.visible.length) {
        TrackList({ model: this.model })
      } else {
        EmptyState($r('sys.symbol.magnifyingglass'), '没有找到匹配的曲目', '请尝试其他关键词或文件格式')
      }
    }.width('100%').layoutWeight(1)
  }
}
