import { uiMaterial } from '@kit.ArkUI';
import { deviceInfo } from '@kit.BasicServicesKit';

// Keep 26-only calls outside build() so older runtimes never evaluate them.
// Use system materials only on controls supported outside Navigation and Tabs.
class MusicSlider implements AttributeModifier<SliderAttribute> {
  private material?: uiMaterial.Material;

  constructor(material?: uiMaterial.Material) {
    this.material = material;
  }

  applyNormalAttribute(control: SliderAttribute): void {
    if (!this.material || deviceInfo.sdkApiVersion < 26) return;
    if (deviceInfo.apiAvailable('26.0.0')) {
      control.systemMaterial(this.material);
    }
  }
}

class MusicSelect implements AttributeModifier<SelectAttribute> {
  private button?: uiMaterial.Material;
  private menu?: uiMaterial.Material;

  constructor(button?: uiMaterial.Material, menu?: uiMaterial.Material) {
    this.button = button;
    this.menu = menu;
  }

  applyNormalAttribute(control: SelectAttribute): void {
    if (!this.button || !this.menu || deviceInfo.sdkApiVersion < 26) return;
    if (deviceInfo.apiAvailable('26.0.0')) {
      control.systemMaterial(this.button).menuSystemMaterial(this.menu);
    }
  }
}

export class Immersive {
  readonly api: number = deviceInfo.sdkApiVersion;
  readonly available: boolean = false;
  private panel?: uiMaterial.Material;
  readonly slider: MusicSlider = new MusicSlider();
  readonly plainSlider: MusicSlider = new MusicSlider();
  readonly select: MusicSelect = new MusicSelect();
  readonly plainSelect: MusicSelect = new MusicSelect();

  popup(options: CustomPopupOptions, enabled: boolean): CustomPopupOptions {
    if (this.available && deviceInfo.sdkApiVersion >= 26) {
      if (deviceInfo.apiAvailable('26.0.0')) {
        options.systemMaterial = enabled ? this.panel : uiMaterial.Material.empty;
      }
    }
    return options;
  }

  constructor() {
    if (deviceInfo.sdkApiVersion < 26 || !deviceInfo.apiAvailable('26.0.0')) return;
    try {
      if (!uiMaterial.isImmersiveMaterialSupported() ||
        uiMaterial.getMaterialInfo().state === uiMaterial.MaterialState.DISABLE) return;
      this.slider = new MusicSlider(new uiMaterial.ImmersiveMaterial({
        style: uiMaterial.ImmersiveStyle.ULTRA_THIN
      }));
      this.select = new MusicSelect(new uiMaterial.ImmersiveMaterial({
        style: uiMaterial.ImmersiveStyle.ULTRA_THIN, interactive: true,
        lightEffect: { color: $r('app.color.accent') }
      }), new uiMaterial.ImmersiveMaterial({ style: uiMaterial.ImmersiveStyle.THICK }));
      this.plainSlider = new MusicSlider(uiMaterial.Material.empty);
      this.plainSelect = new MusicSelect(uiMaterial.Material.empty, uiMaterial.Material.empty);
      this.panel = new uiMaterial.ImmersiveMaterial({ style: uiMaterial.ImmersiveStyle.ULTRA_THICK });
      this.available = true;
    } catch (_) {
      // The original red/black or red/white controls remain usable.
    }
  }
}
