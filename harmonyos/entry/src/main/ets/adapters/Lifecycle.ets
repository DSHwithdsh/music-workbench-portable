import { window } from '@kit.ArkUI';

// The manifest declares a single UIAbility. Keep the page model out of the Ability entry point.
export class Lifecycle {
  static main?: window.Window;
  static inactive?: () => void;
  static beforeClose?: () => boolean;
  static foreground?: () => void;
  static visibility?: (shown: boolean) => void;
  static cleanup?: () => void;

  static release(): void {
    const handler = Lifecycle.cleanup;
    Lifecycle.inactive = undefined;
    Lifecycle.main = undefined;
    Lifecycle.beforeClose = undefined;
    Lifecycle.foreground = undefined;
    Lifecycle.visibility = undefined;
    Lifecycle.cleanup = undefined;
    handler?.();
  }
}
