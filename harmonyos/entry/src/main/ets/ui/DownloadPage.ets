import { LengthMetrics } from '@kit.ArkUI';
import { Workspace } from '../core/Workspace';
import { Downloads } from '../adapters/Downloads';
import { PRIVATE_BUFFER } from '../adapters/DownloadFile';
import { folderName } from '../adapters/Files';
import { CATEGORIES, EXPORT_TYPES, ServiceItem, serviceQuality } from '../core/Catalog';
import { DownloadLayout, previewNames } from '../core/DownloadPlan';
import { fileSize, two } from '../core/Library';
import { Preset } from '../core/Profiles';
import { Action, Caption, Heading, InfoBadge } from './Controls';
import { AMDLConnection } from './AMDLConnection';

@ComponentV2
struct AvailableSong {
  @Require @Param downloads: Downloads;
  @Require @Param file: ServiceItem;

  @Computed get selected(): boolean { return this.downloads.selected.includes(this.file.asset_id); }

  build() {
    Row({ space: 12 }) {
      Checkbox().width(19).height(19).margin(2).select(this.selected).selectedColor($r('app.color.action'))
        .accessibilityText('选择 ' + this.file.title)
        .onChange((checked: boolean) => { if (checked !== this.selected) this.downloads.toggle(this.file); })
      Column({ space: 5 }) {
        Text((this.file.track > 0 ? (this.file.disc > 1 ? this.file.disc.toString() + '-' : '') +
          two(this.file.track) + '   ' : '') + this.file.title)
          .fontColor(this.selected ? $r('app.color.accent') : $r('app.color.ink')).fontWeight(FontWeight.Medium)
          .fontSize(16).maxLines(1).textOverflow({ overflow: TextOverflow.Ellipsis })
        if (this.file.artist || this.file.album) {
          Caption({ value: [this.file.artist, this.file.album].filter((s: string) => !!s).join(' · ') })
        }
      }.layoutWeight(1).alignItems(HorizontalAlign.Start)
      Column({ space: 5 }) {
        InfoBadge({ text: serviceQuality(this.file) })
        Caption({ value: fileSize(this.file.bytes) })
      }.alignItems(HorizontalAlign.End)
    }.width('100%').height(69).padding({ left: 15, right: 15 }).borderRadius(12)
    .backgroundColor(this.selected ? $r('app.color.tint') : $r('app.color.surface'))
    .onClick(() => this.downloads.toggle(this.file))
  }
}

@ComponentV2
export struct DownloadPage {
  @Require @Param model: Workspace;
  @Require @Param downloads: Downloads;
  @Local reviewing: boolean = false;
  private formats: string[] = ['全部音源'].concat(EXPORT_TYPES);

  @Builder
  sourcePicker() {
    Select(this.formats.map((title: string): SelectOption => ({ value: title })))
      .id('downloadSource').value(this.downloads.source || '全部音源')
      .selected(this.downloads.source ? this.formats.indexOf(this.downloads.source) : 0)
      .height(36).font({ size: 14 }).backgroundColor($r('app.color.tint')).fontColor($r('app.color.accent'))
      .selectedOptionBgColor($r('app.color.tint')).selectedOptionFontColor($r('app.color.accent'))
      .onSelect((i: number) => {
        if (!this.formats[i] || (i ? this.formats[i] : '') === this.downloads.source) return;
        this.downloads.source = i ? this.formats[i] : '';
        this.downloads.invalidate();
      })
  }

  @Builder
  query() {
    Row({ space: 8 }) {
      Action({ label: '歌曲检索', primary: !this.downloads.links, run: () => {
        if (this.downloads.links) this.downloads.setLinks(false);
      } })
      Action({ label: '链接下载', primary: this.downloads.links, run: () => {
        if (!this.downloads.links) this.downloads.setLinks(true);
      } })
      this.sourcePicker()
      Blank()
      if (!this.model.compact) {
        Caption({ value: (this.downloads.local ? '本机 · ' : this.downloads.hosted ? 'HTTPS · ' :
          this.downloads.desktopSession ? '本机服务 · ' : '已连接 · ') + this.downloads.count.toString() + ' 首' +
          (this.downloads.reportSkipped ? ' · 跳过 ' + this.downloads.reportSkipped.toString() + ' 项' : '') })
      }
      Action({ label: this.downloads.desktopSession ? '断开并停止' : '断开',
        available: !this.downloads.unfinished && !this.downloads.pairing && !this.downloads.busy && !this.downloads.reading,
        run: () => { this.downloads.disconnect(); } })
    }.width('100%')
    Row({ space: 8 }) {
      if (this.downloads.links) {
        TextArea({ text: this.downloads.draft, placeholder: '粘贴歌曲、专辑、艺人或歌单链接，多条可换行' })
          .id('downloadLinks').fontSize(14).fontColor($r('app.color.ink')).backgroundColor($r('app.color.surface'))
          .height(this.model.height > 600 ? 72 : 48).layoutWeight(1).borderRadius(12).maxLength(16384)
          .caretColor($r('app.color.accent')).selectedBackgroundColor($r('app.color.tint'))
          .onChange((s: string) => {
            // ArkUI may emit the initial value when mounting a prefilled editor.
            // Only a real edit supersedes a lookup started on the search page.
            if (s === this.downloads.draft) return;
            this.downloads.draft = s;
            this.downloads.invalidate();
          })
      } else {
        Select(CATEGORIES.map((s: string): SelectOption => ({ value: s })))
          .value(CATEGORIES[this.downloads.category]).selected(this.downloads.category).height(40).font({ size: 14 })
          .fontColor($r('app.color.ink')).backgroundColor($r('app.color.surface'))
          .selectedOptionBgColor($r('app.color.tint')).selectedOptionFontColor($r('app.color.accent'))
          .onSelect((i: number) => {
            if (CATEGORIES[i] && this.downloads.category !== i) {
              this.downloads.category = i;
              this.downloads.invalidate();
            }
          })
        Search({ value: this.downloads.term, placeholder: '筛选可下载的歌曲，留空查看全部' })
          .id('downloadQuery').height(42).layoutWeight(1).borderRadius(12)
          .backgroundColor($r('app.color.surface')).fontColor($r('app.color.ink'))
          .caretStyle({ color: $r('app.color.accent') }).selectedBackgroundColor($r('app.color.tint'))
          .maxLength(160).onSubmit(() => { this.downloads.search(); })
          .onChange((value: string) => {
            if (this.downloads.term === value) return;
            this.downloads.term = value;
            this.downloads.invalidate();
          })
      }
      Action({ label: this.downloads.busy ? '查询中' : this.downloads.links ? '查询全部链接' : '检索', primary: true,
        available: !this.downloads.busy && (!this.downloads.links || !!this.downloads.draft.trim()),
        run: () => { this.downloads.search(); } })
    }.width('100%')
  }

  @Builder
  status() {
    if (this.downloads.message || this.downloads.omitted) {
      Text(this.downloads.message + (this.downloads.omitted && this.downloads.message.startsWith('仅查询') ?
        '，其中 ' + this.downloads.omitted.toString() + ' 项未找到' : '')).id('downloadMessage').width('100%')
        .fontSize(14).lineHeight(21).fontColor(this.downloads.failure ? $r('app.color.danger') : $r('app.color.muted'))
    }
  }

  @Builder
  results() {
    Column({ space: 10 }) {
      this.query()
      this.status()
      if (this.downloads.rows.length) {
        List({ space: 7 }) {
          ForEach(this.downloads.rows, (file: ServiceItem) => {
            ListItem() { AvailableSong({ downloads: this.downloads, file: file }) }
          }, (file: ServiceItem) => file.asset_id)
        }.width('100%').layoutWeight(1)
        Row({ space: 8 }) {
          Action({ label: this.downloads.selected.length === this.downloads.rows.length ? '取消全选' : '全选',
            run: () => this.downloads.selectAll() })
          Caption({ value: this.downloads.rows.length.toString() + ' / ' + this.downloads.total.toString() + ' 首' })
          if (this.downloads.total > this.downloads.rows.length) {
            Action({ label: '加载更多', run: () => { this.downloads.search(true); }, available: !this.downloads.busy })
          }
          Blank()
          Action({ label: '选择输出 · ' + this.downloads.selected.length.toString() + ' 首',
            run: () => { this.reviewing = true; this.downloads.status(''); }, primary: true,
            available: !this.downloads.busy && !!this.downloads.selected.length })
        }.width('100%')
      } else {
        Blank()
      }
    }.width('100%').layoutWeight(1)
  }

  @Builder
  mode(name: string, id: string) {
    Action({ label: name, primary: this.downloads.modes.includes(id), run: () => {
      this.downloads.toggleMode(id);
      this.downloads.status('');
    } })
  }

  private preview(): string {
    const song = this.downloads.chosen[0];
    if (!song || !this.downloads.modes.length) return '';
    try {
      const layout = new DownloadLayout(song, this.model.settings.folderLayout);
      const names = previewNames(song, this.downloads.modes);
      return '首曲预览  ' + layout.prefix + names.join('、');
    } catch (_) {
      return '所选格式不适用于这首歌，请选择原文件';
    }
  }

  @Builder
  layoutMode(name: string, id: string) {
    Action({ label: name, primary: this.model.settings.folderLayout === id, run: () => {
      this.model.settings.folderLayout = id;
      this.model.settings.saveSoon();
    } })
  }

  @Builder
  review() {
    Column({ space: 12 }) {
      Row({ space: 12 }) {
        Action({ label: '返回选歌', run: () => { this.reviewing = false; this.downloads.status(''); } })
        Heading({ title: '保存 ' + this.downloads.chosen.length.toString() + ' 首歌曲' })
        Blank()
        Caption({ value: '音源 ' + fileSize(this.downloads.chosen.reduce((sum: number, file: ServiceItem) =>
          sum + file.bytes, 0)) })
      }.width('100%')
      Scroll() {
        Column({ space: 12 }) {
          Column({ space: 12 }) {
            Heading({ title: '输出格式 · 可多选' })
            Flex({ wrap: FlexWrap.Wrap, space: { main: LengthMetrics.vp(8), cross: LengthMetrics.vp(8) } }) {
              this.mode('原文件', 'original')
              ForEach(this.model.profiles, (item: Preset) => {
                this.mode(item.title, item.id)
              }, (item: Preset) => item.id)
            }.width('100%')
            Caption({ value: 'AAC 和 MP3 音源只能保存原文件。原文件保留全部原始内容。' })
            Divider().color($r('app.color.line'))
            Flex({ wrap: FlexWrap.Wrap, alignItems: ItemAlign.Center,
              space: { main: LengthMetrics.vp(8), cross: LengthMetrics.vp(8) } }) {
              Text('保存方式').fontSize(15).fontColor($r('app.color.ink')).margin({ right: 8 })
              this.layoutMode('艺人 / 专辑', 'artist_album')
              this.layoutMode('艺人 - 专辑', 'flat_album')
              this.layoutMode('直接保存', 'flat')
            }.width('100%')
            if (this.downloads.modes.length) {
              Text(this.preview()).fontSize(14).lineHeight(21).fontColor($r('app.color.muted'))
                .maxLines(2).textOverflow({ overflow: TextOverflow.Ellipsis }).id('dlPreview')
            }
            Row({ space: 12 }) {
              Text('转码后补全空白标签').fontSize(15).fontColor($r('app.color.ink')).layoutWeight(1)
              Toggle({ type: ToggleType.Switch, isOn: this.model.settings.fillAfterDownload })
                .id('dlFill').selectedColor($r('app.color.action')).accessibilityText('转码后补全空白标签')
                .onChange((value: boolean) => {
                  this.model.settings.fillAfterDownload = value;
                  this.model.settings.saveSoon();
                })
            }.width('100%')
            Row({ space: 12 }) {
              Text('在输出目录及子目录中跳过内容一致的文件').fontSize(15).fontColor($r('app.color.ink')).layoutWeight(1)
              Toggle({ type: ToggleType.Switch, isOn: this.model.settings.skipExisting })
                .selectedColor($r('app.color.action')).accessibilityText('跳过已有文件').onChange((value: boolean) => {
                  this.model.settings.skipExisting = value;
                  this.model.settings.saveSoon();
                })
            }.width('100%')
          }.padding(16).borderRadius(14).alignItems(HorizontalAlign.Start).backgroundColor($r('app.color.surface')).width('100%')
          if (PRIVATE_BUFFER) {
            Caption({ value: '此系统用应用缓存逐首暂存，单首最多 ' +
              fileSize(this.downloads.chosen.reduce((size: number, file: ServiceItem) => Math.max(size, file.bytes), 0)) +
              '。转码另需临时空间，成品保存到所选目录。' })
          }
          if (this.downloads.failure) {
            this.status()
          }
        }.width('100%')
      }.layoutWeight(1).width('100%').align(Alignment.TopStart)
      Row({ space: 10 }) {
        SymbolGlyph($r('sys.symbol.folder')).fontSize(19).fontColor([$r('app.color.accent')])
        Column({ space: 3 }) {
          Text(this.model.settings.output ? folderName(this.model.settings.output) :
            (this.model.settings.unavailableOutput ? '原目录不可用，请重新选择' : '选择输出目录'))
            .fontColor($r('app.color.ink')).fontSize(15).maxLines(1).textOverflow({ overflow: TextOverflow.Ellipsis })
          Caption({ value: this.downloads.modes.length ? '已选 ' + this.downloads.modes.length.toString() +
            ' 种输出 · 同名自动编号' : '请选择输出格式' })
        }.layoutWeight(1).alignItems(HorizontalAlign.Start)
        Action({ label: this.model.settings.output ? '更换目录' : '选择目录', run: () => { this.model.chooseOutput(); },
          available: !this.model.writing && !this.model.picking })
        Action({ label: '开始下载', primary: true, run: () => this.downloads.enqueue(),
          available: !!this.downloads.modes.length && !!this.model.settings.output && !this.model.picking })
      }.width('100%')
    }.width('100%').layoutWeight(1)
  }

  build() {
    if (!this.downloads.connected) {
      AMDLConnection({ model: this.model, downloads: this.downloads })
    } else if (this.reviewing && this.downloads.selected.length) {
      this.review()
    } else {
      this.results()
    }
  }
}
