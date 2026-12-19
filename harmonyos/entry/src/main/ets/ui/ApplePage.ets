import { Workspace } from '../core/Workspace';
import { CATEGORIES, canonical, kindLabel, RecordItem, references, STORES } from '../core/Catalog';
import { duration, two } from '../core/Library';
import { Action, Caption, Heading, InfoBadge } from './Controls';

@ComponentV2
struct ResultRow {
  @Require @Param model: Workspace;
  @Require @Param row: RecordItem;

  @Computed get selected(): boolean {
    return this.row.ref.kind === 'song' && this.model.apple.selected.includes(this.row.ref.id);
  }

  private drill(): void {
    const row = this.row;
    if (row.ref.kind === 'song' && !row.albumId) return;
    this.model.apple.focus = row;
    this.model.apple.search(row.ref.country, row.ref.kind === 'song' ? row.albumRef() : row.ref, true);
  }

  build() {
    Row({ space: 12 }) {
      if (this.row.ref.kind === 'song') {
        Checkbox().width(19).height(19).margin(2).select(this.selected)
          .selectedColor($r('app.color.action')).accessibilityText('选择 ' + this.row.title)
          .onChange((checked: boolean) => {
            if (checked !== this.selected) this.model.apple.toggle(this.row);
          })
      }
      if (this.row.cover) {
        Image(this.row.cover).width(46).height(46).borderRadius(7).objectFit(ImageFit.Cover)
          .backgroundColor($r('app.color.raised')).draggable(false)
      } else {
        SymbolGlyph($r('sys.symbol.music')).fontSize(24).fontColor([$r('app.color.accent')]).width(42)
      }
      Column({ space: 5 }) {
        Text((this.model.apple.parent?.ref.kind === 'album' && this.row.number > 0 ?
          (this.row.disc > 1 ? this.row.disc.toString() + '-' : '') + two(this.row.number) + '   ' : '') +
          this.row.title).maxLines(1).textOverflow({ overflow: TextOverflow.Ellipsis })
          .fontColor(this.selected ? $r('app.color.accent') : $r('app.color.ink')).fontWeight(FontWeight.Medium).fontSize(16)
        Text([this.row.ref.kind === 'artist' ? '艺人' : this.row.artist,
          this.row.ref.kind === 'song' ? this.row.album : this.row.genre, this.row.year].filter((t: string) => !!t).join(' · '))
          .fontColor($r('app.color.muted')).fontSize(13).maxLines(1).textOverflow({ overflow: TextOverflow.Ellipsis })
      }.layoutWeight(1).alignItems(HorizontalAlign.Start)
      .onClick(() => this.model.apple.toggle(this.row))
      .parallelGesture(TapGesture({ count: 2 }).onAction(() => {
        if (this.row.ref.kind !== 'song') this.drill();
      }))
      if (!this.model.narrow && this.row.ref.kind === 'song') {
        Caption({ value: duration(this.row.durationMs) })
      } else if (!this.model.narrow && this.row.ref.kind === 'album' && this.row.count > 0) {
        Caption({ value: this.row.count.toString() + ' 首' })
      }
      if (this.row.ref.kind !== 'song') {
        Action({ label: this.row.ref.kind === 'album' ? '曲目' : '专辑', run: () => this.drill() })
      } else if (this.row.albumId && this.model.apple.parent?.ref.kind !== 'album' && !this.model.compact) {
        Action({ label: '查看专辑', run: () => this.drill() })
      }
      if (this.row.ref.kind !== 'artist') {
        Action({ label: this.row.ref.kind === 'album' ? '下载专辑' : '下载',
          run: () => this.model.prepareDownload([this.row.ref]) })
      }
    }.width('100%').height(70).padding({ left: 15, right: 14 }).borderRadius(12)
    .backgroundColor(this.selected ? $r('app.color.tint') : $r('app.color.surface'))
  }
}

@ComponentV2
export struct ApplePage {
  @Require @Param model: Workspace;

  aboutToAppear(): void {
    if (!this.model.downloads.connected) this.model.apple.unfilter();
  }

  private submit(): void {
    const directory = this.model.apple;
    if (directory.busy) return;
    if (!/https?:\/\//i.test(directory.query)) {
      directory.search(this.model.settings.storefront);
      return;
    }
    try {
      const links = references(directory.query);
      if (links.length === 1 && links[0].kind !== 'playlist') {
        directory.search(links[0].country, links[0]);
      } else {
        this.model.prepareDownload(links);
      }
    } catch (error) {
      this.model.notify((error as Error).message);
    }
  }

  @Builder
  filters() {
    Row({ space: 8 }) {
      Select(CATEGORIES.map((name: string): SelectOption => ({ value: name })))
        .id('appleCategory').value(CATEGORIES[this.model.apple.category]).selected(this.model.apple.category)
        .height(40).font({ size: 14 }).fontColor($r('app.color.ink')).backgroundColor($r('app.color.surface'))
        .selectedOptionBgColor($r('app.color.tint')).selectedOptionFontColor($r('app.color.accent'))
        .onSelect((i: number) => {
          if (CATEGORIES[i] && this.model.apple.category !== i) {
            this.model.apple.category = i;
            this.model.apple.reset();
          }
        })
      Search({ value: this.model.apple.query, placeholder: this.model.narrow ? '搜索或粘贴链接' : '歌名、专辑、艺人或 Apple Music 链接' })
        .id('appleQuery').layoutWeight(1).height(42).borderRadius(12).fontColor($r('app.color.ink'))
        .caretStyle({ color: $r('app.color.accent') }).selectedBackgroundColor($r('app.color.tint'))
        .backgroundColor($r('app.color.surface')).maxLength(16384)
        .allowDrop(this.model.inputDropTypes).onDragMove((event: DragEvent) => this.model.hover(event))
        .onDragLeave(() => { this.model.dragging = false; }).onDrop((e: DragEvent) => { this.model.drop(e, true); })
        .onChange((value: string) => {
          if (this.model.apple.query === value) return;
          this.model.apple.query = value;
          if (!value) this.model.apple.reset();
        })
        .onSubmit(() => this.submit())
      Select(STORES.map((store: string): SelectOption => ({ value: store.toUpperCase() })))
        .id('storefront').selected(STORES.indexOf(this.model.settings.storefront))
        .value(this.model.settings.storefront.toUpperCase()).height(40).font({ size: 14 })
        .fontColor($r('app.color.accent')).backgroundColor($r('app.color.tint')).accessibilityText('商店地区')
        .selectedOptionBgColor($r('app.color.tint')).selectedOptionFontColor($r('app.color.accent'))
        .onSelect((i: number) => {
          if (STORES[i] && this.model.settings.storefront !== STORES[i]) {
            this.model.settings.storefront = STORES[i];
            this.model.settings.saveSoon();
            this.model.apple.reset();
          }
        })
      if (this.model.apple.busy) {
        Action({ label: '停止', run: () => this.model.apple.reset() })
      } else {
        Action({ label: /https?:\/\//i.test(this.model.apple.query) ? '解析链接' : '搜索',
          primary: true, available: !!this.model.apple.query.trim(), run: () => this.submit() })
      }
    }.width('100%')
  }

  @Builder
  heading() {
    Row({ space: 10 }) {
      if (this.model.apple.canReturn) {
        Action({ label: '返回', run: () => this.model.apple.back() })
      }
      if (this.model.apple.parent) {
        Text(this.model.apple.parent.title).fontSize(17).fontWeight(FontWeight.Medium).fontColor($r('app.color.ink'))
          .maxLines(1).textOverflow({ overflow: TextOverflow.Ellipsis }).layoutWeight(1)
        if (this.model.apple.parent.ref.kind === 'album') {
          Action({ label: '下载专辑', run: () => {
            if (this.model.apple.parent) this.model.prepareDownload([this.model.apple.parent.ref]);
          } })
        }
      } else {
        Text(this.model.apple.filtered ? '可下载 · ' + this.model.apple.visible.length.toString() + ' 项' :
          this.model.apple.message).fontSize(14).lineHeight(20).layoutWeight(1)
          .fontColor(this.model.apple.error ? $r('app.color.danger') : $r('app.color.muted'))
      }
      if (this.model.apple.songs.length > 0) {
        Action({ label: this.model.apple.selected.length === this.model.apple.songs.length ? '取消全选' : '全选歌曲',
          run: () => this.model.apple.selectAll() })
        Action({ label: '下载所选 ' + this.model.apple.selected.length.toString(), primary: true,
          available: this.model.apple.selected.length > 0, run: () => this.model.prepareDownload(this.model.apple.chosen) })
      }
    }.width('100%')
  }

  @Builder
  start() {
    Column({ space: 12 }) {
      Row({ space: 12 }) {
        SymbolGlyph($r('sys.symbol.magnifyingglass')).fontSize(26).fontColor([$r('app.color.accent')])
        Heading({ title: '在 Apple Music 找歌' })
      }.width('100%')
      Text('选择地区，输入关键词或粘贴链接。打开专辑可查看曲目，也可以勾选多首一起下载。')
        .fontSize(15).lineHeight(24).fontColor($r('app.color.muted'))
      Divider().color($r('app.color.line'))
      Row({ space: 10 }) {
        InfoBadge({ text: this.model.downloads.connected ? (this.model.downloads.local ? '本机成品' : '已连接') : '未选择来源' })
        Blank()
        Action({ label: '批量粘贴链接', run: () => {
          this.model.downloads.setLinks(true);
          this.model.downloads.showQueue = false;
          this.model.go(1);
        } })
        Action({ label: this.model.downloads.connected ? '查看可下载歌曲' : '选择下载来源', run: () => {
          this.model.downloads.setLinks(false);
          this.model.downloads.showQueue = false;
          this.model.go(1);
          if (this.model.downloads.connected) this.model.downloads.search();
        } })
      }.width('100%')
    }.width('100%').alignItems(HorizontalAlign.Start).padding(20)
    .backgroundColor($r('app.color.surface')).borderRadius(15)
  }

  build() {
    Column({ space: 12 }) {
      this.filters()
      if (this.model.apple.searched) {
        this.heading()
        if (this.model.apple.visible.length) {
          List({ space: 7 }) {
            ForEach(this.model.apple.visible, (row: RecordItem) => {
              ListItem() { ResultRow({ model: this.model, row: row }) }
            }, (row: RecordItem) => canonical(row.ref))
          }.layoutWeight(1).width('100%')
          Row({ space: 10 }) {
            if (this.model.apple.parent) {
              Caption({ value: this.model.apple.message })
            } else if (this.model.apple.focus) {
              InfoBadge({ text: kindLabel(this.model.apple.focus.ref.kind) })
              Text(this.model.apple.focus.title).layoutWeight(1).fontSize(14).fontColor($r('app.color.muted'))
                .maxLines(1).textOverflow({ overflow: TextOverflow.Ellipsis })
            }
            Blank()
            Action({ label: '在 Apple Music 打开', run: () => {
              const target = this.model.apple.parent ?? this.model.apple.focus;
              if (target) this.model.openApple(target.ref);
            } })
          }.width('100%')
        } else {
          if (this.model.apple.filtered) {
            Text('未找到可下载的歌曲').fontSize(15).lineHeight(22).fontColor($r('app.color.muted'))
          } else if (this.model.apple.parent) {
            Caption({ value: this.model.apple.message })
          }
          Blank()
        }
      } else {
        Scroll() {
          this.start()
        }.width('100%').layoutWeight(1).align(Alignment.TopStart)
      }
    }.width('100%').layoutWeight(1)
  }
}
