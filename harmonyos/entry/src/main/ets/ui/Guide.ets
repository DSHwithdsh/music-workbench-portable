import { Workspace, PAGES } from '../core/Workspace';
import { Action, Caption } from './Controls';

interface Step {
  topic: string;
  icon: Resource;
  title: string;
  first: string;
  second: string;
  note: string;
  target: number;
}

const STEPS: Step[] = [
  { topic: '找音乐', icon: $r('sys.symbol.magnifyingglass'), title: '从一首歌开始',
    first: '选好商店地区，输入歌名、专辑名或艺人名，按回车搜索 Apple 曲库。',
    second: '双击专辑看曲目，勾选几首，或直接选「下载专辑」。已有链接也能直接粘贴。',
    note: '想听电脑里的歌？拖入音频文件，或按 Ctrl + O。', target: 0 },
  { topic: '选择来源', icon: $r('sys.symbol.arrow_down_circle'), title: '查找可下载的音频',
    first: '在「导入已有下载」选择任务报告和本地目录。也可点「通过清单链接」，粘贴 HTTPS 清单地址。',
    second: '想在这台电脑上运行下载服务？打开「本机服务设置」。已有服务可直接选择连接文件配对。',
    note: '「只看可下载」按当前来源筛选。本地成品可以离线使用。', target: 1 },
  { topic: '保存歌曲', icon: $r('sys.symbol.folder'), title: '选好格式和位置',
    first: '勾选可下载的歌曲，选「原文件」保留原音质，也可以选 FLAC、AAC 等输出格式。',
    second: '选择输出目录，点「开始下载」。队列里可以暂停、继续，或只重试失败的歌。',
    note: '默认核对已有文件。遇到同名但内容不同的歌，会另存一份。', target: 1 },
  { topic: '音乐库', icon: $r('sys.symbol.music_note_list'), title: '把音乐留在喜欢的地方',
    first: '选择「扫描文件夹」，然后按需设为默认音乐库。下次打开工作台会重新检查并扫描。',
    second: '音乐库可以放在外置盘。断开时工作台会提醒你重新连接，或选择另一个文件夹。',
    note: '按 Ctrl + Shift + O 选择文件夹。扫描只读取文件。', target: 4 },
  { topic: '处理音频', icon: $r('sys.symbol.waveform'), title: '拖入文件，预览后再保存',
    first: '在「本地转码」拖入多首歌，选预设和输出目录。整轨音频可和 CUE 一起拖入。',
    second: '在「标签与歌词」把歌曲、歌词或封面一起拖入，逐项确认匹配结果，再保存副本。',
    note: 'Ctrl + 1 到 7 切换页面。按 F1 或在设置里重新打开本指南。', target: 3 }
];

@ComponentV2
export struct Guide {
  @Require @Param model: Workspace;

  @Computed get step(): Step { return STEPS[this.model.guide] ?? STEPS[0]; }

  @Builder
  hint(index: number) {
    Row({ space: 12 }) {
      Text(index.toString()).fontSize(13).fontWeight(FontWeight.Bold).fontColor($r('app.color.accent'))
        .width(24).height(24).textAlign(TextAlign.Center).borderRadius(12).backgroundColor($r('app.color.tint'))
      Text(index === 1 ? this.step.first : this.step.second).fontSize(15).fontColor($r('app.color.ink')).lineHeight(24).layoutWeight(1)
    }.width('100%').alignItems(VerticalAlign.Top)
  }

  @Builder
  contents() {
    Column({ space: 16 }) {
      Row({ space: 12 }) {
        SymbolGlyph(this.step.icon).fontSize(27).fontColor([$r('app.color.accent')])
        Text(this.step.title).fontSize(23).fontWeight(FontWeight.Bold).fontColor($r('app.color.ink')).layoutWeight(1)
      }.width('100%')
      this.hint(1)
      this.hint(2)
      Text(this.step.note).fontColor($r('app.color.muted')).fontSize(14).lineHeight(22)
        .padding({ top: 12, left: 14, right: 14, bottom: 12 }).backgroundColor($r('app.color.canvas'))
        .width('100%').borderRadius(10)
    }.width('100%').alignItems(HorizontalAlign.Start)
  }

  build() {
    Column() {
      Column({ space: 15 }) {
        Row({ space: 10 }) {
          Image($r('app.media.app_icon')).width(28).height(28)
          Text('Music 工作台 · 使用指南').fontSize(16).fontWeight(FontWeight.Medium).fontColor($r('app.color.ink'))
          Caption({ value: (this.model.guide + 1).toString() + ' / ' + STEPS.length.toString() })
          Blank()
          Button('跳过指南', { type: ButtonType.Normal }).id('guideSkip').height(34)
            .fontSize(14).fontColor($r('app.color.muted')).backgroundColor(Color.Transparent)
            .keyboardShortcut(FunctionKey.ESC, []).onClick(() => this.model.endGuide())
        }.width('100%')
        Row({ space: 6 }) {
          ForEach(STEPS, (item: Step, i: number) => {
            Button(item.topic, { type: ButtonType.Normal }).id('guideTopic' + i.toString()).height(34).layoutWeight(1)
              .fontSize(14).padding(0).borderRadius(9)
              .fontColor(this.model.guide === i ? $r('app.color.accent') : $r('app.color.muted'))
              .backgroundColor(this.model.guide === i ? $r('app.color.tint') : $r('app.color.raised'))
              .onClick(() => { this.model.guide = i; })
          }, (item: Step) => item.topic)
        }.width('100%')
        Scroll() {
          this.contents()
        }.align(Alignment.TopStart).layoutWeight(1).width('100%')
        Row({ space: 10 }) {
          Action({ label: '前往' + PAGES[this.step.target], run: () => this.model.endGuide(this.step.target) })
          Blank()
          if (this.model.guide > 0) {
            Button('上一步', { type: ButtonType.Normal }).fontSize(14).height(36).borderRadius(10)
              .fontColor($r('app.color.ink')).backgroundColor($r('app.color.raised'))
              .keyboardShortcut(FunctionKey.DPAD_LEFT, []).onClick(() => { this.model.guide--; })
          }
          Button(this.model.guide === STEPS.length - 1 ? '完成' : '下一步', { type: ButtonType.Normal })
            .id('guideNext').fontSize(14).height(36).width(100).borderRadius(10)
            .fontColor($r('app.color.on_action')).backgroundColor($r('app.color.action')).defaultFocus(true)
            .keyboardShortcut(FunctionKey.DPAD_RIGHT, []).onClick(() => {
              if (this.model.guide === STEPS.length - 1) this.model.endGuide();
              else this.model.guide++;
            })
        }.width('100%')
      }.width('92%').constraintSize({ maxWidth: 610, maxHeight: 416 }).height('92%').padding(24).borderRadius(22)
      .backgroundColor($r('app.color.surface')).alignItems(HorizontalAlign.Start)
    }.width('100%').height('100%').backgroundColor('#72000000').justifyContent(FlexAlign.Center)
  }
}
