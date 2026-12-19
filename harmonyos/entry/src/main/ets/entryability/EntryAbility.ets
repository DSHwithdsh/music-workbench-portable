import { Lifecycle } from '../adapters/Lifecycle';
import { UIAbility } from '@kit.AbilityKit';
import { window } from '@kit.ArkUI';
import { hilog } from '@kit.PerformanceAnalysisKit';

export default class EntryAbility extends UIAbility {
  private stage?: window.WindowStage;

  private visibility = (event: window.WindowStageEventType): void => {
    if (event === window.WindowStageEventType.SHOWN || event === window.WindowStageEventType.HIDDEN) {
      Lifecycle.visibility?.(event === window.WindowStageEventType.SHOWN);
      hilog.info(0x0000, 'MusicWorkbench', '窗口可见性变化 · %{public}d', event);
    }
  };

  onPrepareToTerminate(): boolean {
    return Lifecycle.beforeClose?.() ?? false;
  }

  onForeground(): void {
    hilog.info(0x0000, 'MusicWorkbench', '主窗口进入前台');
    Lifecycle.foreground?.();
  }

  onBackground(): void {
    hilog.info(0x0000, 'MusicWorkbench', '主窗口进入后台');
  }

  onDestroy(): void {
    Lifecycle.release();
  }

  onWindowStageDestroy(): void {
    this.stage?.off('windowStageEvent', this.visibility);
    this.stage = undefined;
  }

  onWindowStageCreate(stage: window.WindowStage): void {
    this.stage = stage;
    stage.on('windowStageEvent', this.visibility);
    stage.loadContent('pages/Index').catch(() => {
      hilog.error(0x0000, 'MusicWorkbench', '主窗口内容加载失败');
    });
  }
}
