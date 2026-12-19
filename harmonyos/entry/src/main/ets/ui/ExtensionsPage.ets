import { Workspace } from '../core/Workspace';
import { duration, fileSize } from '../core/Library';
import { FormatCount, Statistics } from '../core/Statistics';
import { Action, Caption, Heading, InfoBadge } from './Controls';

@ComponentV2
export struct ExtensionsPage {
  @Require @Param model: Workspace;

  @Computed get summary(): Statistics {
    return new Statistics(this.model.settings.statistics ? this.model.tracks : []);
  }

  @Builder
  numberCell(name: string, amount: string) {
    Column({ space: 6 }) {
      Text(amount).fontSize(20).fontWeight(FontWeight.Medium).fontColor($r('app.color.ink'))
      Caption({ value: name })
    }.layoutWeight(1).alignItems(HorizontalAlign.Start)
  }

  @Builder
  localStatistics() {
    Column({ space: 17 }) {
      Row({ space: 12 }) {
        Stack() {
          SymbolGlyph($r('sys.symbol.waveform')).fontSize(23).fontColor([$r('app.color.accent')])
        }.width(44).height(44).backgroundColor($r('app.color.tint')).borderRadius(12)
        Column({ space: 5 }) {
          Heading({ title: '曲库统计' })
          Caption({ value: '仅统计本次导入的音乐，不联网' })
        }.layoutWeight(1).alignItems(HorizontalAlign.Start)
        InfoBadge({ text: this.model.settings.statistics ? '已启用' : '已停用' })
        Toggle({ type: ToggleType.Switch, isOn: this.model.settings.statistics })
          .id('statsSwitch').accessibilityText('启用曲库统计').selectedColor($r('app.color.action'))
          .onChange((enabled: boolean) => {
            this.model.settings.statistics = enabled;
            this.model.settings.log(enabled ? '已启用曲库统计' : '已停用曲库统计');
            this.model.settings.save();
          })
      }.width('100%')
      if (this.model.settings.statistics) {
        Divider().color($r('app.color.line'))
        if (this.model.tracks.length) {
          Row({ space: 8 }) {
            this.numberCell('曲目', this.model.tracks.length.toString())
            this.numberCell('专辑', this.summary.albums.toString())
            this.numberCell('艺术家', this.summary.artists.toString())
            this.numberCell('总时长', duration(this.summary.durationMs))
            if (!this.model.narrow) {
              this.numberCell('文件大小', fileSize(this.summary.size))
            }
          }.width('100%')
          ForEach(this.summary.types, (format: FormatCount) => {
            Row({ space: 14 }) {
              Text(format.name).fontSize(14).fontColor($r('app.color.ink')).width(78)
              Progress({ value: format.count, total: this.model.tracks.length, type: ProgressType.Linear })
                .color($r('app.color.accent')).backgroundColor($r('app.color.track')).layoutWeight(1)
              Text(format.count.toString() + ' 首').width(75).fontSize(14).fontColor($r('app.color.muted'))
                .textAlign(TextAlign.End)
            }.width('100%')
          }, (format: FormatCount) => format.name + '/' + format.count.toString() + '/' + this.model.tracks.length.toString())
          Row({ space: 16 }) {
            Caption({ value: '含封面 ' + this.summary.pictures.toString() })
            Caption({ value: '内嵌歌词 ' + this.summary.lyrics.toString() })
            Caption({ value: 'Hi-Res ' + this.summary.hiRes.toString() })
            Blank()
            Action({ label: '浏览音乐库', run: () => this.model.go(4) })
          }.width('100%')
        } else {
          Caption({ value: '添加文件或扫描文件夹后，将在这里显示专辑、时长与格式分布。' })
        }
      }
    }.width('100%').padding(20).backgroundColor($r('app.color.surface')).borderRadius(16)
    .alignItems(HorizontalAlign.Start)
  }

  build() {
    Scroll() {
      Column({ space: 14 }) {
        this.localStatistics()
        Column({ space: 10 }) {
          Row({ space: 12 }) {
            Heading({ title: 'Navidrome' })
            InfoBadge({ text: '待接入' })
          }.width('100%')
          Text('服务器连接、歌单、文件同步和助手配对暂未开放。本版本不接收账号或密钥。')
            .fontSize(14).lineHeight(22).fontColor($r('app.color.muted'))
        }.width('100%').padding(20).backgroundColor($r('app.color.surface')).borderRadius(16)
        .alignItems(HorizontalAlign.Start)
        Caption({ value: '仅启用随应用安装的内置模块。Windows 和 macOS 扩展包无法直接装入。' })
      }.width('100%').alignItems(HorizontalAlign.Start)
    }.width('100%').layoutWeight(1).align(Alignment.TopStart)
  }
}
