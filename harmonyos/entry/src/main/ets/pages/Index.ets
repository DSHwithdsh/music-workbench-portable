import nativeAudio from 'libworkbench.so';

@Entry
@Component
struct Index {
  @State selected: number = 4;
  private titles: string[] = ['搜索与发现', '下载与任务', '本地转码', '标签与歌词', '音乐库', '扩展中心', '设置'];

  build() {
    Row() {
      Column({ space: 8 }) {
        Row({ space: 12 }) {
          Image($r('app.media.app_icon')).width(36).height(36)
          Text('Music 工作台').fontSize(18).fontWeight(FontWeight.Bold).fontColor($r('app.color.ink'))
        }.height(76)
        ForEach(this.titles, (title: string, index: number) => {
          Button(title, { type: ButtonType.Normal })
            .width('100%').height(44).borderRadius(10)
            .fontColor(index === this.selected ? $r('app.color.accent') : $r('app.color.muted'))
            .backgroundColor(index === this.selected ? $r('app.color.tint') : Color.Transparent)
            .onClick(() => { this.selected = index; })
        })
      }.width(204).height('100%').padding(16).backgroundColor($r('app.color.rail'))
      Column({ space: 18 }) {
        Text(this.titles[this.selected]).fontSize(26).fontWeight(FontWeight.Bold).fontColor($r('app.color.ink'))
        Text('0.1.0 开发中 · 原生音频组件').fontColor($r('app.color.muted'))
        Text(nativeAudio.versions()).fontColor($r('app.color.accent'))
      }.layoutWeight(1).height('100%').padding(32).alignItems(HorizontalAlign.Start)
    }.width('100%').height('100%').backgroundColor($r('app.color.canvas'))
  }
}
