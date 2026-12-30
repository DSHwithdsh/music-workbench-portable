// Test fixture only. Capture just the synthetic in-process tools window.
// Never enumerate the desktop, read another application's pixels or capture credentials.
#import <AppKit/AppKit.h>

// Simulate the system appearance for the whole test process. Overriding only
// the owner window changes ttk's palette but leaves Aqua child bezels unchanged.
int fixture_appearance(int dark) {
    if (!NSThread.isMainThread) return 0;
    NSApp.appearance = dark < 0 ? nil : [NSAppearance appearanceNamed:
                          (dark ? NSAppearanceNameDarkAqua : NSAppearanceNameAqua)];
    return 1;
}

int capture_tools(const char *title, const char *path) {
    if (!NSThread.isMainThread || !title || !path) return 0;
    @autoreleasepool {
        NSString *name = [NSString stringWithUTF8String:title];
        if (!([name isEqual:@"Navidrome · 临时连接"] || [name isEqual:@"Navidrome · 本机服务器"])) return 0;
        for (NSWindow *window in NSApp.windows) {
            if (!window.visible || ![window.title isEqual:name]) continue;
            NSView *view = window.contentView;
            [window displayIfNeeded];
            [view layoutSubtreeIfNeeded];
            NSBitmapImageRep *rep = [view bitmapImageRepForCachingDisplayInRect:view.bounds];
            if (!rep) return 0;
            [view cacheDisplayInRect:view.bounds toBitmapImageRep:rep];
            NSData *png = [rep representationUsingType:NSBitmapImageFileTypePNG properties:@{}];
            return [png writeToFile:[NSString stringWithUTF8String:path] options:NSDataWritingAtomic error:NULL];
        }
    }
    return 0;
}
