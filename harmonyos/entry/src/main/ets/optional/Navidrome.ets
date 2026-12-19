import { Heading, InfoBadge } from '../ui/Controls';

export const HAS_NAVIDROME: boolean = false;

@ComponentV2
export struct NavidromePanel {
  build() {
    Column({ space: 10 }) {
      Row({ space: 12 }) {
        Heading({ title: 'Navidrome' })
        InfoBadge({ text: '未安装' })
      }.width('100%')
      Text('如需连接自己的服务器，可选用带 Navidrome 扩展的安装包。下载和本地处理可独立使用。')
        .fontSize(14).lineHeight(22).fontColor($r('app.color.muted'))
    }.width('100%').padding(20).backgroundColor($r('app.color.surface')).borderRadius(16)
    .alignItems(HorizontalAlign.Start)
  }
}
