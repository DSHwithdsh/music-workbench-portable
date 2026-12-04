// Set a desktop size for GUI screenshots in this disposable runner's login session.
#include <CoreGraphics/CoreGraphics.h>
#include <IOKit/graphics/IOGraphicsTypes.h>
#include <float.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static void print_mode(const char *label, CGDisplayModeRef mode) {
    if (mode) {
        printf("%s %zux%zu logical, %zux%zu pixels, %.1f Hz, desktop=%d interlaced=%d\n", label,
               CGDisplayModeGetWidth(mode), CGDisplayModeGetHeight(mode),
               CGDisplayModeGetPixelWidth(mode), CGDisplayModeGetPixelHeight(mode),
               CGDisplayModeGetRefreshRate(mode), CGDisplayModeIsUsableForDesktopGUI(mode),
               !!(CGDisplayModeGetIOFlags(mode) & kDisplayModeInterlacedFlag));
    } else {
        printf("%s unavailable\n", label);
    }
}

int main(void) {
    CGDirectDisplayID display = CGMainDisplayID();
    CGDisplayModeRef initial = CGDisplayCopyDisplayMode(display);
    print_mode("Current mode", initial);
    const char *runner = getenv("RUNNER_ENVIRONMENT");
    if (!initial || !runner || strcmp(runner, "github-hosted") != 0) {
        puts("Mode selection skipped (requires a hosted runner with a desktop).");
        if (initial) CGDisplayModeRelease(initial);
        return 0;
    }
    const size_t current_width = CGDisplayModeGetWidth(initial);
    const size_t current_height = CGDisplayModeGetHeight(initial);
    CGDisplayModeRelease(initial);
    if (current_width >= 1440 && current_height >= 900) {
        puts("Current desktop already meets the target.");
        return 0;
    }
    CFArrayRef modes = CGDisplayCopyAllDisplayModes(display, NULL);
    CGDisplayModeRef best = NULL;
    double best_distance = DBL_MAX;
    for (CFIndex i = 0, n = modes ? CFArrayGetCount(modes) : 0; i < n; i++) {
        CGDisplayModeRef mode = (CGDisplayModeRef)CFArrayGetValueAtIndex(modes, i);
        print_mode("Available mode", mode);
        size_t w = CGDisplayModeGetWidth(mode), h = CGDisplayModeGetHeight(mode);
        if (!CGDisplayModeIsUsableForDesktopGUI(mode) ||
            (CGDisplayModeGetIOFlags(mode) & kDisplayModeInterlacedFlag) ||
            w < current_width || h < current_height || (w == current_width && h == current_height)) continue;
        double dx = (double)w - 1440, dy = (double)h - 900;
        double distance = dx * dx + dy * dy;
        if (distance < best_distance) {
            best = mode;
            best_distance = distance;
        }
    }
    if (best) {
        print_mode("Selected mode", best);
        CGDisplayConfigRef config = NULL;
        CGError result = CGBeginDisplayConfiguration(&config);
        if (result == kCGErrorSuccess) {
            result = CGConfigureDisplayWithDisplayMode(config, display, best, NULL);
            if (result == kCGErrorSuccess)
                result = CGCompleteDisplayConfiguration(config, kCGConfigureForSession);
            else
                CGCancelDisplayConfiguration(config);
        }
        printf("Session mode switch %s (CGError %d).\n", result ? "unavailable" : "accepted", (int)result);
    } else {
        puts("No larger compatible mode available; using the existing desktop.");
    }
    if (modes) CFRelease(modes);
    CGDisplayModeRef actual = CGDisplayCopyDisplayMode(display);
    print_mode("Actual desktop", actual);
    if (actual) CGDisplayModeRelease(actual);
    return 0;
}
