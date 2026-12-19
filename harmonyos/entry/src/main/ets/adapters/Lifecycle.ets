// The manifest declares a single UIAbility. Keep the page model out of the Ability entry point.
export class Lifecycle {
  static beforeClose?: () => boolean;
  static foreground?: () => void;
  static visibility?: (shown: boolean) => void;
  static cleanup?: () => void;

  static release(): void {
    const handler = Lifecycle.cleanup;
    Lifecycle.beforeClose = undefined;
    Lifecycle.foreground = undefined;
    Lifecycle.visibility = undefined;
    Lifecycle.cleanup = undefined;
    handler?.();
  }
}
