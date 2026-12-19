import { Lifecycle } from '../adapters/Lifecycle';
import { UIAbility } from '@kit.AbilityKit';
import { window } from '@kit.ArkUI';
import { hilog } from '@kit.PerformanceAnalysisKit';

export default class EntryAbility extends UIAbility {
  onPrepareToTerminate(): boolean {
    return Lifecycle.beforeClose?.() ?? false;
  }

  onDestroy(): void {
    Lifecycle.release();
  }

  onWindowStageCreate(stage: window.WindowStage): void {
    stage.loadContent('pages/Index').catch(() => {
      hilog.error(0x0000, 'MusicWorkbench', '主窗口内容加载失败');
    });
  }
}
