import { UIAbility } from '@kit.AbilityKit';
import { window } from '@kit.ArkUI';

export default class EntryAbility extends UIAbility {
  onWindowStageCreate(stage: window.WindowStage): void {
    stage.loadContent('pages/Index').then(async () => {
      const win = stage.getMainWindowSync();
      await win.resize(890, 1030);
      await win.moveWindowTo(70, 140);
    }).catch(() => {});
  }
}
