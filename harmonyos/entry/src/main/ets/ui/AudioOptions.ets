import { Workspace } from '../core/Workspace';
import { DEPTHS, describeDsp, Preset, preset, RATES, SavedPreset, validName } from '../core/Profiles';
import { Action, Caption, Heading, InfoBadge } from './Controls';

@ComponentV2
export struct AudioOptions {
  @Require @Param model: Workspace;
  @Event close: () => void = () => {};
  @Local rate: number = 0;
  @Local bits: number = 0;
  @Local level: number = 5;
  @Local name: string = '';
  @Local removing: string = '';

  aboutToAppear(): void {
    this.rate = this.model.settings.sampleRate;
    this.bits = this.model.settings.bitDepth;
    this.level = this.model.settings.compression;
  }

  @Computed get compatible(): boolean {
    return !this.model.activeProfile.capability || this.bits !== 24;
  }

  @Computed get nameAvailable(): boolean {
    return validName(this.name.trim()) && !this.model.settings.custom.some((p: SavedPreset) => p.name === this.name.trim());
  }

  private apply(settings: SavedPreset, save: boolean): void {
    if (save && (!this.nameAvailable || this.model.settings.custom.length >= 32)) return;
    const config = this.model.settings;
    if (save) config.custom = [settings].concat(config.custom);
    config.profile = settings.profile;
    config.compression = settings.compression;
    config.sampleRate = settings.sampleRate;
    config.bitDepth = settings.bitDepth;
    config.save();
    this.close();
  }

  private current(save: boolean): void {
    if (!this.compatible) return;
    const settings: SavedPreset = { name: this.name.trim(), profile: this.model.settings.profile,
      sampleRate: this.rate, bitDepth: this.bits, compression: this.level };
    this.apply(settings, save);
  }

  private remove(name: string): void {
    if (this.removing !== name) {
      this.removing = name;
      return;
    }
    this.model.settings.custom = this.model.settings.custom.filter((p: SavedPreset) => p.name !== name);
    this.removing = '';
    this.model.settings.save();
  }

  @Builder
  values() {
    Column({ space: 12 }) {
      Row({ space: 10 }) {
        Heading({ title: '采样率' })
        Blank()
        ForEach(RATES, (value: number) => {
          Action({ label: value ? (value / 1000).toString() + ' kHz' : '原采样率',
            primary: this.rate === value, run: () => { this.rate = value; } })
        }, (n: number) => n.toString())
      }.width('100%')
      Row({ space: 10 }) {
        Heading({ title: '位深' })
        Blank()
        ForEach(DEPTHS, (value: number) => {
          Action({ label: value ? value.toString() + ' 位' : '原位深', primary: this.bits === value,
            available: value !== 24 || !this.model.activeProfile.capability, run: () => { this.bits = value; } })
        }, (n: number) => n.toString())
      }.width('100%')
      if (this.model.settings.profile === 'flac') {
        Row({ space: 10 }) {
          Heading({ title: 'FLAC 压缩等级' })
          Blank()
          Slider({ min: 0, max: 8, step: 1, value: this.level }).id('audioCompression')
            .width('42%').height(32).trackThickness(4).trackColor($r('app.color.track'))
            .selectedColor($r('app.color.accent')).blockSize({ width: 14, height: 14 }).blockColor($r('app.color.accent'))
            .onChange((n: number) => { this.level = Math.round(n); })
          InfoBadge({ text: this.level.toString() })
        }.width('100%')
      }
      Text(this.model.activeProfile.capability ?
        '系统编码器接收 16 位、44.1 或 48 kHz。若要处理高解析度文件，请在上方明确选择这两项。' :
        '调整采样率或降低位深会改变音频数据。降低位深时加入三角抖动。CUE 分轨始终保留原规格。')
        .fontSize(13).lineHeight(20).fontColor($r('app.color.muted')).width('100%')
    }.padding(18).width('100%').backgroundColor($r('app.color.surface')).borderRadius(14)
  }

  @Builder
  record(item: SavedPreset) {
    Row({ space: 10 }) {
      Column({ space: 5 }) {
        Text(item.name).fontSize(15).fontColor($r('app.color.ink')).fontWeight(FontWeight.Medium)
          .maxLines(1).textOverflow({ overflow: TextOverflow.Ellipsis })
        Caption({ value: preset(item.profile).title + '  ·  ' + describeDsp(item.sampleRate, item.bitDepth) +
          (item.profile === 'flac' ? '  ·  压缩 ' + item.compression.toString() : '') })
      }.layoutWeight(1).alignItems(HorizontalAlign.Start)
      if (this.removing === item.name) {
        Action({ label: '取消', run: () => { this.removing = ''; } })
      } else if (this.model.profiles.some((p: Preset) => p.id === item.profile)) {
        Action({ label: '使用', run: () => this.apply(item, false) })
      } else {
        Caption({ value: '编码器不可用' })
      }
      Action({ label: this.removing === item.name ? '确认删除' : '删除', run: () => this.remove(item.name) })
    }.width('100%').height(54)
  }

  @Builder
  saved() {
    Column({ space: 12 }) {
      Row({ space: 10 }) {
        Heading({ title: '我的预设' })
        Blank()
        Caption({ value: this.model.settings.custom.length.toString() + ' / 32' })
      }.width('100%')
      Row({ space: 10 }) {
        TextInput({ text: this.name, placeholder: '新预设名称' }).id('presetName').maxLength(24)
          .allowDrop(this.model.inputDropTypes)
          .onDragMove((event: DragEvent) => { this.model.hover(event); })
          .onDragLeave(() => { this.model.dragging = false; })
          .onDrop((event: DragEvent) => { this.model.drop(event, true); })
          .fontSize(14).height(38).layoutWeight(1).borderRadius(10).backgroundColor($r('app.color.raised'))
          .fontColor($r('app.color.ink')).placeholderColor($r('app.color.muted'))
          .onChange((text: string) => { this.name = text; })
        Action({ label: '保存并使用', available: this.compatible && this.nameAvailable && this.model.settings.custom.length < 32,
          run: () => this.current(true) })
      }.width('100%')
      if (this.name.trim() && !this.nameAvailable) {
        Text('名称重复或含有无效字符').fontColor($r('app.color.warn')).fontSize(13).width('100%')
      }
      ForEach(this.model.settings.custom, (item: SavedPreset) => {
        Divider().color($r('app.color.line'))
        this.record(item)
      }, (item: SavedPreset) => item.name)
    }.padding(18).width('100%').backgroundColor($r('app.color.surface')).borderRadius(14)
  }

  build() {
    Column({ space: 12 }) {
      Row({ space: 10 }) {
        Heading({ title: '音频参数' })
        InfoBadge({ text: this.model.activeProfile.title })
        Blank()
        Action({ label: '返回', run: this.close })
        Action({ label: '应用参数', primary: true, available: this.compatible, run: () => this.current(false) })
      }.width('100%')
      Scroll() {
        Column({ space: 12 }) {
          this.values()
          this.saved()
        }.width('100%')
      }.layoutWeight(1).width('100%').align(Alignment.TopStart)
    }.layoutWeight(1).width('100%')
  }
}
