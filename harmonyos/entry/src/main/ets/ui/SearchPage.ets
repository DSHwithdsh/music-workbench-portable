import { ApplePage } from './ApplePage';
import { reference } from '../core/Catalog';
import { Workspace } from '../core/Workspace';
import { filterTracks, MusicLink, Track } from '../core/Library';
import { Action, Caption, Heading, InfoBadge } from './Controls';

@ComponentV2
export struct SearchPage {
  @Require @Param model: Workspace;

  @Computed get results(): Track[] {
    const query = this.model.discovery.trim();
    return query && !this.isLink ? filterTracks(this.model.tracks, query).slice(0, 40) : [];
  }

  @Computed get isLink(): boolean {
    return /https?:\/\//i.test(this.model.discovery);
  }

  @Builder
  localResult(track: Track) {
    Button({ type: ButtonType.Normal }) {
      Row({ space: 12 }) {
        SymbolGlyph($r('sys.symbol.music')).fontSize(20).fontColor([$r('app.color.accent')])
        Column({ space: 6 }) {
          Text(track.title).fontColor($r('app.color.ink')).fontSize(16).fontWeight(FontWeight.Medium)
            .maxLines(1).textOverflow({ overflow: TextOverflow.Ellipsis })
          Caption({ value: track.artist + '  ·  ' + track.album })
        }.layoutWeight(1).alignItems(HorizontalAlign.Start)
        InfoBadge({ text: track.info.format })
        SymbolGlyph($r('sys.symbol.play_fill')).fontSize(17).fontColor([$r('app.color.accent')])
      }.width('100%')
    }.width('100%').height(68).padding({ left: 18, right: 18 }).borderRadius(12)
    .backgroundColor($r('app.color.surface')).onClick(() => {
      this.model.focusOn(track);
      if (!this.model.confirmFocus) this.model.play(track);
    })
  }

  @Builder
  quickAccess() {
    Column({ space: 15 }) {
      Row({ space: 10 }) {
        Heading({ title: '当前音乐库' })
        InfoBadge({ text: this.model.tracks.length.toString() + ' 首' })
        Blank()
        if (this.model.tracks.length) {
          Action({ label: '按专辑浏览', run: () => {
            this.model.query = '';
            this.model.format = '';
            this.model.albumKey = '';
            this.model.byAlbum = true;
            this.model.go(4);
          } })
        }
      }.width('100%')
      if (this.model.tracks.length) {
        Text('输入曲名、专辑或艺术家即可试听。多个关键词用空格分隔。')
          .fontColor($r('app.color.muted')).fontSize(14).lineHeight(23)
      } else {
        Text('添加音乐文件或扫描文件夹后，即可按曲目、专辑和艺术家搜索。')
          .fontColor($r('app.color.muted')).fontSize(14).lineHeight(23)
      }
    }.padding(20).width('100%').alignItems(HorizontalAlign.Start)
    .backgroundColor($r('app.color.surface')).borderRadius(14)
  }

  build() {
    Column({ space: 12 }) {
      Row({ space: 8 }) {
        Action({ label: 'Apple 曲库', primary: !this.model.localSearch, run: () => { this.model.localSearch = false; } })
        Action({ label: '本地音乐', primary: this.model.localSearch, run: () => { this.model.localSearch = true; } })
        Blank()
        if (!this.model.localSearch && this.model.downloads.connected && this.model.apple.rows.length > 0) {
          Action({ label: this.model.apple.filtered ? '全部结果' : this.model.apple.checking ? '取消筛选' : '只看可下载',
            run: () => { this.model.filterAvailable(); } })
        } else if (!this.model.narrow) {
          Action({ label: '可下载歌曲', run: () => {
            this.model.downloads.setLinks(false);
            this.model.downloads.showQueue = false;
            this.model.go(1);
            if (this.model.downloads.connected) this.model.downloads.search();
          } })
        }
      }.width('100%')
      if (this.model.localSearch) {
        this.local()
      } else {
        ApplePage({ model: this.model })
      }
    }.width('100%').layoutWeight(1)
  }

  @Builder
  local() {
    Column({ space: 14 }) {
      Row({ space: 10 }) {
        Search({ value: this.model.discovery, placeholder: '搜本地音乐或粘贴 Apple Music 链接' })
          .allowDrop(this.model.inputDropTypes)
          .onDragMove((event: DragEvent) => { this.model.hover(event); })
          .onDragLeave(() => { this.model.dragging = false; })
          .onDrop((event: DragEvent) => { this.model.drop(event, true); })
          .caretStyle({ color: $r('app.color.accent') }).selectedBackgroundColor($r('app.color.tint'))
            .id('discoverText').layoutWeight(1).height(44).borderRadius(12).fontColor($r('app.color.ink'))
          .backgroundColor($r('app.color.surface')).maxLength(16384)
          .onChange((text: string) => {
            this.model.links = [];
            this.model.linkError = '';
            this.model.discovery = text;
          })
          .onSubmit(() => this.model.discover())
        Action({ label: this.isLink ? '解析链接' : '查看全部结果', run: () => this.model.discover(),
          primary: true, available: !!this.model.discovery.trim() && (this.isLink || this.results.length > 0) })
      }.width('100%')
      if (this.model.linkError) {
        Text(this.model.linkError).fontColor($r('app.color.danger')).fontSize(14).width('100%')
      }
      if (this.model.links.length) {
        Row({ space: 10 }) {
          Heading({ title: '识别结果' })
          Action({ label: '查询下载', run: () => {
            this.model.prepareDownload(this.model.links.map((l: MusicLink) => reference(l)));
          } })
          InfoBadge({ text: '已去重 · ' + this.model.links.length.toString() + ' 条' })
        }.width('100%')
        List({ space: 8 }) {
          ForEach(this.model.links, (link: MusicLink) => {
            ListItem() {
              Row({ space: 16 }) {
                InfoBadge({ text: link.kind })
                Text(link.identifier).fontSize(15).fontColor($r('app.color.ink')).copyOption(CopyOptions.InApp)
                  .maxLines(2).layoutWeight(1)
                Caption({ value: '地区  ' + link.country.toUpperCase() })
              }.width('100%').padding(16).borderRadius(12).backgroundColor($r('app.color.surface'))
            }
          }, (link: MusicLink) => link.country + link.kind + link.identifier)
        }.width('100%').layoutWeight(1)
      } else if (this.results.length) {
        List({ space: 8 }) {
          ForEach(this.results, (track: Track) => {
            ListItem() { this.localResult(track) }
          }, (track: Track) => track.uri + track.info.stamp)
        }.width('100%').layoutWeight(1)
      } else if (this.model.discovery.trim() && !this.isLink) {
        Text('当前音乐库没有匹配的曲目').fontSize(15).fontColor($r('app.color.muted')).layoutWeight(1)
      } else {
        Scroll() {
          Column({ space: 12 }) {
            this.quickAccess()
            Column({ space: 10 }) {
              Row({ space: 10 }) {
                Heading({ title: 'Apple Music 分享链接' })
                InfoBadge({ text: '离线解析' })
              }.width('100%')
              Text('支持专辑、歌曲、艺人和歌单链接。多条链接请用空格分隔，解析时只提取资源类型、地区和编号。')
                .fontSize(14).lineHeight(22).fontColor($r('app.color.muted'))
            }.width('100%').padding(20).backgroundColor($r('app.color.surface')).borderRadius(14)
            .alignItems(HorizontalAlign.Start)
          }.width('100%')
        }.layoutWeight(1).width('100%').align(Alignment.TopStart)
      }
    }.width('100%').layoutWeight(1)
  }
}
