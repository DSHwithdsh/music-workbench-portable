import { common } from '@kit.AbilityKit';
import { Lifecycle } from '../adapters/Lifecycle';
import { Workspace, PAGES } from '../core/Workspace';
import { VERSION } from '../adapters/Settings';
import { Action, InfoBadge, Caption, Heading, IconAction } from '../ui/Controls';
import { LibraryStatus, LocationDialogs } from '../ui/LocationDialogs';
import { LibraryPage } from '../ui/LibraryPage';
import { ConvertPage, TasksPage } from '../ui/Tasks';
import { ExtensionsPage } from '../ui/ExtensionsPage';
import { SearchPage } from '../ui/SearchPage';
import { SettingsPage } from '../ui/SettingsPage';
import { TagsPage } from '../ui/Tags';
import { ReceiveSong } from '../ui/ReceiveSong';
import { Guide } from '../ui/Guide';
import { PlayerBar } from '../ui/PlayerBar';

@Entry
@ComponentV2
struct Index {
  @Local model: Workspace = new Workspace();
  private icons: Resource[] = [$r('sys.symbol.magnifyingglass'), $r('sys.symbol.arrow_down_circle'),
    $r('sys.symbol.waveform'), $r('sys.symbol.label'), $r('sys.symbol.music_note_list'),
    $r('sys.symbol.puzzle'), $r('sys.symbol.gearshape')];

  aboutToAppear(): void {
    this.model.start(this.getUIContext().getHostContext() as common.UIAbilityContext);
  }

  onBackPress(): boolean {
    if (this.model.guide >= 0 && !this.model.confirmExit) {
      this.model.endGuide();
      return true;
    }
    return false;
  }

  aboutToDisappear(): void {
    Lifecycle.release();
  }

  @Builder
  tab(index: number) {
    Button({ type: ButtonType.Normal }) {
      Row({ space: 12 }) {
        SymbolGlyph(this.icons[index]).fontSize(19)
          .fontColor([this.model.page === index ? $r('app.color.accent') : $r('app.color.muted')])
        if (!this.model.compact) {
          Text(PAGES[index]).fontSize(15).fontWeight(this.model.page === index ? FontWeight.Medium : FontWeight.Normal)
            .fontColor(this.model.page === index ? $r('app.color.accent') : $r('app.color.ink'))
          Blank()
          if (index === 1 && this.model.downloads.current) {
            Text(this.model.downloads.current.progress.toString() + '%').fontSize(12).fontColor($r('app.color.accent'))
          } else if (index === 1 && this.model.queue.current) {
            Text(this.model.queue.current.progress.toString() + '%').fontSize(12).fontColor($r('app.color.accent'))
          }
        }
      }.width('100%').justifyContent(this.model.compact ? FlexAlign.Center : FlexAlign.Start)
    }.id('page' + index.toString()).height(this.model.height > 545 ? 42 : 38).width('100%').borderRadius(10)
    .padding({ left: this.model.compact ? 0 : 14, right: this.model.compact ? 0 : 10 })
    .accessibilityText(PAGES[index]).keyboardShortcut((index + 1).toString(), [ModifierKey.CTRL])
    .backgroundColor(this.model.page === index ? $r('app.color.tint') : Color.Transparent)
    .onClick(() => { this.model.go(index); })
  }

  @Builder
  navigation() {
    Column({ space: 5 }) {
      Row({ space: 10 }) {
        Image($r('app.media.app_icon')).width(34).height(34)
        if (!this.model.compact) {
          Text('Music 工作台').fontSize(17).fontWeight(FontWeight.Bold).fontColor($r('app.color.ink'))
        }
      }.height(this.model.height > 545 ? 64 : 40).margin({ bottom: this.model.height > 545 ? 6 : 0 })
      this.tab(0)
      this.tab(1)
      Divider().color($r('app.color.line')).margin({ top: 8, bottom: 8 }).width('85%')
      this.tab(2)
      this.tab(3)
      this.tab(4)
      this.tab(5)
      Blank()
      Button({ type: ButtonType.Normal }) {
        Row({ space: 12 }) {
          SymbolGlyph($r('sys.symbol.questionmark_circle')).fontSize(19).fontColor([$r('app.color.muted')])
          if (!this.model.compact) {
            Text('使用指南').fontSize(15).fontColor($r('app.color.ink'))
          }
        }.width('100%').justifyContent(this.model.compact ? FlexAlign.Center : FlexAlign.Start)
      }.height(38).width('100%').borderRadius(10).backgroundColor(Color.Transparent)
      .padding({ left: this.model.compact ? 0 : 14 }).keyboardShortcut(FunctionKey.F1, [])
      .accessibilityText('使用指南').id('openGuide').onClick(() => { this.model.guide = 0; })
      this.tab(6)
      if (!this.model.compact && this.model.height > 580) {
        Row() {
          Caption({ value: 'HarmonyOS PC' })
          Blank()
          Caption({ value: VERSION })
        }.padding({ left: 14, right: 14 }).margin({ top: 8, bottom: 6 }).width('100%')
      }
    }.height('100%').width(this.model.compact ? 66 : 184).padding(this.model.compact ? 9 : 12)
    .backgroundColor($r('app.color.rail'))
  }

  @Builder
  pageHeader() {
    Row({ space: 10 }) {
      Text(PAGES[this.model.page]).fontSize(25).fontWeight(FontWeight.Bold).fontColor($r('app.color.ink'))
      if (this.model.page === 4 && this.model.tracks.length && !this.model.narrow) {
        InfoBadge({ text: this.model.tracks.length.toString() + ' 首' })
      }
      Blank()
      if (!this.model.compact && !this.model.scanning && (this.model.page === 2 || this.model.page === 3)) {
        Caption({ value: this.model.dropHint })
      }
      if (this.model.scanning) {
        Caption({ value: '已检查 ' + this.model.scanned.toString() + ' 项' })
        Action({ label: '停止扫描', run: () => this.model.cancelScan() })
      } else {
        if (this.model.page === 4 && this.model.inbox.available) {
          ReceiveSong({ model: this.model })
        }
        Button({ type: ButtonType.Normal }) {
          Row({ space: 7 }) {
            SymbolGlyph($r('sys.symbol.folder')).fontSize(16).fontColor([$r('app.color.ink')])
            Text('扫描文件夹').fontSize(14).fontColor($r('app.color.ink'))
          }
        }.id('addFolder').height(36).padding({ left: 14, right: 14 }).borderRadius(10)
        .backgroundColor($r('app.color.surface')).onClick(() => { this.model.browse(true, true); })
        .keyboardShortcut('o', [ModifierKey.CTRL, ModifierKey.SHIFT]).enabled(!this.model.picking)
        Button({ type: ButtonType.Normal }) {
          Row({ space: 6 }) {
            SymbolGlyph($r('sys.symbol.plus')).fontSize(15).fontColor([$r('app.color.on_action')])
            Text('添加文件').fontSize(14).fontWeight(FontWeight.Medium).fontColor($r('app.color.on_action'))
          }
        }.id('addFiles').height(36).padding({ left: 14, right: 14 }).borderRadius(10)
        .backgroundColor($r('app.color.action')).onClick(() => { this.model.browse(false); })
        .keyboardShortcut('o', [ModifierKey.CTRL]).enabled(!this.model.picking)
      }
    }.height(this.model.height < 600 ? 60 : 76).width('100%')
  }

  @Builder
  notes() {
    Row({ space: 10 }) {
      InfoBadge({ text: '0.1.0 开发版' })
      Text('支持 Apple 曲库检索、导入已有下载、断点续传和批量入库。')
        .fontSize(13).lineHeight(19).fontColor($r('app.color.ink')).layoutWeight(1)
      IconAction({ icon: $r('sys.symbol.xmark'), label: '关闭本版本更新说明', run: () => {
        this.model.settings.showNotes = false;
        this.model.settings.save();
      } })
    }.padding({ left: 12, right: 6, top: 5, bottom: 5 }).width('100%')
    .backgroundColor($r('app.color.surface')).borderRadius(12).margin({ bottom: 12 })
  }

  @Builder
  content() {
    if (this.model.page === 4) {
      LibraryPage({ model: this.model })
    } else if (this.model.page === 3) {
      TagsPage({ model: this.model })
    } else if (this.model.page === 2) {
      ConvertPage({ model: this.model })
    } else if (this.model.page === 1) {
      TasksPage({ model: this.model })
    } else if (this.model.page === 5) {
      ExtensionsPage({ model: this.model })
    } else if (this.model.page === 6) {
      SettingsPage({ model: this.model })
    } else {
      SearchPage({ model: this.model })
    }
  }

  @Builder
  exitConfirmation() {
    Column() {
      Column({ space: 14 }) {
        Heading({ title: this.model.exiting ? '正在结束任务' : '退出 Music 工作台？' })
        if (this.model.exiting) {
          Caption({ value: '等待写入结束或撤销未完成的副本…' })
        } else {
          if (this.model.queue.current || this.model.downloads.unfinished || this.model.scanning) {
            Text('仍有未完成的任务。退出将停止扫描和队列，已经完成的文件会保留。')
              .fontSize(15).lineHeight(24).fontColor($r('app.color.ink'))
          }
          if (this.model.dirty) {
            Text('当前标签或歌词编辑稿尚未另存，退出将放弃修改。')
              .fontSize(15).lineHeight(24).fontColor($r('app.color.ink'))
          }
          Row({ space: 12 }) {
            Blank()
            Action({ label: '确认退出', run: () => { this.model.exitAfterCancel(); } })
            Action({ label: '留在工作台', primary: true, run: () => { this.model.confirmExit = false; } })
          }.width('100%')
        }
      }.width(390).padding(24).borderRadius(20).backgroundColor($r('app.color.surface'))
      .alignItems(HorizontalAlign.Start)
    }.width('100%').height('100%').backgroundColor('#68000000').justifyContent(FlexAlign.Center)
  }

  @Builder
  editConfirmation() {
    Column() {
      Column({ space: 14 }) {
        Heading({ title: this.model.confirmReset ? '还原为原件标签？' :
          this.model.confirmDrop ? '放弃修改并读取拖入文件？' : '放弃修改并切换曲目？' })
        Text(this.model.confirmReset ? '将清除当前编辑稿中的修改，已生成的副本不受影响。' :
          '当前曲目的修改尚未写入副本。你可以保留编辑稿并返回编辑。')
          .fontSize(15).lineHeight(24).fontColor($r('app.color.muted'))
        Row({ space: 12 }) {
          Blank()
          Action({ label: this.model.confirmReset ? '确认还原' : '放弃并切换',
            run: () => this.model.resolveSwitch(true) })
          Action({ label: '继续编辑', primary: true, run: () => {
            this.model.resolveSwitch(false);
            this.model.go(3);
          } })
        }.width('100%')
      }.width(390).padding(24).borderRadius(20).backgroundColor($r('app.color.surface'))
      .alignItems(HorizontalAlign.Start)
    }.width('100%').height('100%').backgroundColor('#68000000').justifyContent(FlexAlign.Center)
  }

  build() {
    Stack({ alignContent: Alignment.Bottom }) {
      Row() {
        this.navigation()
        Column() {
          Column() {
            this.pageHeader()
            if (this.model.updates.banner && this.model.page !== 6 && !this.model.writing &&
              !this.model.picking && !this.model.scanning && this.model.height > 560) {
              Row({ space: 8 }) {
                Text(this.model.updates.summary).fontSize(14).fontColor($r('app.color.ink')).layoutWeight(1)
                  .maxLines(1).textOverflow({ overflow: TextOverflow.Ellipsis })
                Action({ label: '查看发行说明', run: () => { this.model.viewUpdate(); }, primary: true })
                Action({ label: '跳过此版本', run: () => this.model.updates.skip() })
                IconAction({ icon: $r('sys.symbol.xmark'), label: '稍后提醒',
                  run: () => { this.model.updates.banner = false; } })
              }.width('100%').padding(8).backgroundColor($r('app.color.surface')).borderRadius(12).margin({ bottom: 10 })
            } else if (this.model.settings.showNotes && this.model.page === 4 && this.model.height > 560) {
              this.notes()
            }
            if (this.model.locations.disconnected.length) {
              LibraryStatus({ model: this.model })
            }
            this.content()
          }.layoutWeight(1).width('100%').padding({ left: this.model.compact ? 15 : 24,
            right: this.model.compact ? 15 : 24, bottom: 16 })
          PlayerBar({ model: this.model })
        }.height('100%').layoutWeight(1)
      }.width('100%').height('100%').backgroundColor($r('app.color.canvas'))
      .enabled(this.model.guide < 0 && !this.model.confirmExit && !this.model.confirmFocus && !this.model.confirmReset && !this.model.confirmDrop &&
        !this.model.locations.proposal && !this.model.locations.missing)
      .onDragEnter((event: DragEvent) => { this.model.hover(event); })
      .onDragMove((event: DragEvent) => { this.model.hover(event); })
      .onDragLeave(() => { this.model.dragging = false; })
      .onDrop((event: DragEvent) => { this.model.drop(event); })
      .onAreaChange((_before: Area, value: Area) => {
        this.model.width = Number(value.width);
        this.model.height = Number(value.height);
      })
      if (this.model.confirmExit) {
        this.exitConfirmation()
      } else if (this.model.confirmFocus || this.model.confirmReset || this.model.confirmDrop) {
        this.editConfirmation()
      } else if (this.model.locations.proposal || this.model.locations.missing) {
        LocationDialogs({ model: this.model })
      } else if (this.model.guide >= 0) {
        Guide({ model: this.model })
      } else if (this.model.dragging) {
        Column() {
          Column({ space: 12 }) {
            SymbolGlyph($r('sys.symbol.arrow_down_circle')).fontSize(34).fontColor([$r('app.color.accent')])
            Heading({ title: this.model.scanning || this.model.picking ? '请等当前操作结束后再拖入' : this.model.dropHint })
            Caption({ value: this.model.page === 3 ? '预览匹配结果，不改动原文件' :
              this.model.page === 2 ? '选中本批音频，保留转码预设' : '添加至音乐库' })
          }.padding(28).borderRadius(18).backgroundColor($r('app.color.surface'))
          .border({ width: 2, color: $r('app.color.accent'), style: BorderStyle.Dashed })
        }.width('100%').height('100%').justifyContent(FlexAlign.Center).backgroundColor('#55000000')
        .hitTestBehavior(HitTestMode.None)
      } else if (this.model.status.length) {
        Text(this.model.status).fontSize(14).fontColor($r('app.color.on_action')).backgroundColor($r('app.color.action'))
          .padding({ left: 20, right: 20, top: 12, bottom: 12 }).borderRadius(12).margin({ bottom: 90 })
          .hitTestBehavior(HitTestMode.None)
      }
    }.width('100%').height('100%')
  }
}
