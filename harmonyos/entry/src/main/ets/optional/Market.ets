import { common } from '@kit.AbilityKit';
import { moduleInstallManager as market } from '@kit.AppGalleryKit';
import { MODULE_NAME } from '../core/Extension';

// AppGallery manages the actual install. Never try to install arbitrary files via this API.
export class MarketInstall {
  private task: string = '';
  private timer: number = -1;
  private stopped: boolean = false;
  private update: (status: string) => void;
  private finish: (status: string) => void;

  constructor(update: (status: string) => void, finish: (status: string) => void) {
    this.update = update;
    this.finish = finish;
  }

  close(): void {
    if (this.stopped) return;
    this.stopped = true;
    clearTimeout(this.timer);
    try { market.off('moduleInstallStatus', this.receive); } catch (_) { /* not registered */ }
  }

  private done(status: string): void {
    if (this.stopped) return;
    this.close();
    this.finish(status);
  }

  private receive = (state: market.ModuleInstallSessionState): void => {
    if (this.stopped || (state.modules?.length && !state.modules.includes(MODULE_NAME)) ||
      (this.task && state.taskId && state.taskId !== this.task)) return;
    if (state.taskId) this.task = state.taskId;
    if (state.code === market.RequestErrorCode.MODULE_ALREADY_EXISTS ||
      state.taskStatus === market.TaskStatus.INSTALL_SUCCESSFUL) {
      this.done('');
    } else if (state.code < 0 || state.taskStatus < 0 || state.taskStatus === market.TaskStatus.INSTALL_FAILED ||
      state.taskStatus === market.TaskStatus.DOWNLOAD_FAILED) {
      this.done('未能从应用市场安装，请检查来源、版本和网络');
    } else if (state.code === market.RequestErrorCode.DOWNLOAD_WAIT_WIFI ||
      state.taskStatus === market.TaskStatus.DOWNLOAD_WAIT_WIFI) {
      this.update('正在等待无线局域网');
    } else if (state.taskStatus >= market.TaskStatus.DOWNLOAD_SUCCESSFUL) {
      this.update('正在等待系统安装');
    } else if (state.totalSize && state.downloadedSize) {
      this.update('正在下载 · ' + Math.min(100, Math.floor(100 * state.downloadedSize / state.totalSize)).toString() + '%');
    }
  }

  async start(context: common.UIAbilityContext): Promise<void> {
    try {
      const request = new market.ModuleInstallProvider().createModuleInstallRequest(context);
      if (request.addModule(MODULE_NAME) !== market.ReturnCode.SUCCESS) throw new Error();
      market.on('moduleInstallStatus', this.receive, 180);
      this.timer = setTimeout(() => this.done('安装结果待确认，稍后请刷新扩展'), 180000);
      this.receive(await market.fetchModules(request));
    } catch (_) {
      this.done('请检查应用市场服务是否可用，稍后刷新扩展');
    }
  }

  cancel(): void {
    if (this.stopped) return;
    try {
      if (this.task && market.cancelTask(this.task) === market.ReturnCode.SUCCESS) {
        this.done('已请求取消下载');
        return;
      }
    } catch (_) { /* the system task may already have finished */ }
    this.done('已停止等待，请稍后核对系统安装结果');
  }
}
