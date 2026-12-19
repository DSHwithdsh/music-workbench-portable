import { Workspace } from '../core/Workspace';
import { duration } from '../core/Library';
import { IconAction } from './Controls';

@ComponentV2
export struct PlayerBar {
  @Require @Param model: Workspace;

  build() {
    Row({ space: 12 }) {
      if (!this.model.narrow) {
        if (this.model.cover && (!this.model.playback.track || this.model.playback.track === this.model.focus)) {
          Image(this.model.cover).height(46).width(46).borderRadius(9).objectFit(ImageFit.Cover)
        } else {
          Stack() {
            SymbolGlyph($r('sys.symbol.music')).fontSize(23).fontColor([$r('app.color.accent')])
          }.width(46).height(46).borderRadius(9).backgroundColor($r('app.color.tint'))
        }
      }
      Column({ space: 4 }) {
        Text(this.model.playback.track?.title ?? this.model.focus?.title ?? '尚未选择曲目')
          .fontSize(15).fontColor($r('app.color.ink')).fontWeight(FontWeight.Medium)
          .maxLines(1).textOverflow({ overflow: TextOverflow.Ellipsis })
        Text(this.model.playback.preparingPreview ? '正在准备 ALAC 试听…' :
          this.model.playback.failure || (this.model.playback.track?.artist ?? this.model.focus?.artist ?? '本地试听'))
          .fontSize(12).fontColor(this.model.playback.failure ? $r('app.color.danger') : $r('app.color.muted'))
          .maxLines(1).textOverflow({ overflow: TextOverflow.Ellipsis })
      }.alignItems(HorizontalAlign.Start).width(this.model.narrow ? 110 : '19%')
      Row({ space: 4 }) {
        IconAction({ icon: $r('sys.symbol.backward_end_fill'), label: '上一首', run: () => this.model.step(-1, true), available: this.model.tracks.length > 1 })
        Button({ type: ButtonType.Circle }) {
          SymbolGlyph(this.model.playback.state === 'playing' ? $r('sys.symbol.pause_fill') : $r('sys.symbol.play_fill'))
            .fontSize(19).fontColor([$r('app.color.on_action')])
        }.width(40).height(40).backgroundColor($r('app.color.action'))
        .id('playToggle').accessibilityText(this.model.playback.state === 'playing' ? '暂停试听' : '播放或恢复')
        .enabled(!!this.model.focus && !this.model.playback.preparingPreview).onClick(() => this.model.play())
        .keyboardShortcut('p', [ModifierKey.CTRL])
        IconAction({ icon: $r('sys.symbol.forward_end_fill'), label: '下一首', run: () => this.model.step(1, true), available: this.model.tracks.length > 1 })
      }
      Row({ space: 4 }) {
        Text(duration(this.model.playback.position)).fontSize(12).fontColor($r('app.color.muted'))
        Slider({ value: this.model.playback.position, min: 0, max: Math.max(1, this.model.playback.duration),
          step: 1, style: SliderStyle.OutSet })
          .id('playPosition').layoutWeight(1).trackThickness(4).blockSize({ width: 12, height: 12 })
          .selectedColor($r('app.color.accent'))
          .attributeModifier(this.model.settings.lightSense ? this.model.settings.materials.slider :
            this.model.settings.materials.plainSlider)
          .trackColor($r('app.color.track'))
          .blockColor($r('app.color.accent')).accessibilityText('试听进度')
          .enabled(this.model.playback.state === 'playing' || this.model.playback.state === 'paused')
          .onChange((value: number, mode: SliderChangeMode) => {
            this.model.playback.seek(value, mode === SliderChangeMode.End || mode === SliderChangeMode.Click);
          })
        Text(duration(this.model.playback.duration || this.model.focus?.info.durationMs || 0))
          .fontSize(12).fontColor($r('app.color.muted'))
      }.layoutWeight(1)
      if (!this.model.narrow) {
        Row() {
          SymbolGlyph(this.model.settings.volume > 0 ? $r('sys.symbol.speaker_wave_2') : $r('sys.symbol.speaker_wave_3_slash'))
            .fontSize(17).fontColor([$r('app.color.muted')])
          Slider({ value: this.model.settings.volume, min: 0, max: 100, step: 1 })
            .id('playVolume').width(94).blockSize({ width: 10, height: 10 }).trackThickness(4)
            .attributeModifier(this.model.settings.lightSense ? this.model.settings.materials.slider :
              this.model.settings.materials.plainSlider)
            .trackColor($r('app.color.track')).selectedColor($r('app.color.accent'))
            .blockColor($r('app.color.accent')).accessibilityText('试听音量')
            .onChange((value: number) => this.model.playback.volume(value))
        }
      }
      if (this.model.playback.track) {
        IconAction({ icon: $r('sys.symbol.stop_circle'), label: '停止试听', run: () => this.model.playback.stop() })
      }
    }.height(76).width('100%').padding({ left: 20, right: 20 }).backgroundColor($r('app.color.surface'))
    .border({ width: { top: 1 }, color: $r('app.color.line') })
  }
}
