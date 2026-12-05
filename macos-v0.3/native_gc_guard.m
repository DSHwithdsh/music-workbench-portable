// Keeps GameControllerUI's alert presentation assertions from running their trapping deinit.
//
// GCUINavigationSession hands out AlertPresentationAssertion tokens through
// -acquireAlertPresentationAssertion: and expects -invalidate on a token before it dies.
// On macOS 27.2.1 the navigation session is torn down when the app stops being the active
// process (a controller connects while the app is frontmost, then another app takes focus),
// and tokens that are still outstanding are left in this process's autorelease pool. The
// token's deinit traps with brk #1 when the pool drains, which in this app happens in Tk's
// per-iteration pool (-[TKApplication(TKInit) _resetAutoreleasePool]) and kills the process
// with SIGTRAP.
//
// The tokens belong to the framework, not to this app: the app never acquires one, never
// presents an alert through the session and cannot invalidate a token the framework already
// abandoned. Keeping the token alive is the only action that cannot itself trap, so the
// framework's own references and teardown stay untouched and one small object leaks per
// controller connection instead of the process dying.
//
// The class only becomes visible in the Objective-C runtime after dyld has finished the image,
// so the guard rescans on the main queue and after short delays in addition to the immediate
// pass that runs when the image is added.
#import <Foundation/Foundation.h>
#import <objc/runtime.h>
#import <mach-o/dyld.h>
#import <dlfcn.h>
#import <string.h>

static void MWKeepAssertionTokenAlive(id self, SEL _cmd) {
    // Deliberately does not call the original dealloc: that deinit is what traps.
}

static void MWGuardAssertionTokens(void) {
    SEL deallocSelector = NSSelectorFromString(@"dealloc");
    unsigned int count = 0;
    Class *classes = objc_copyClassList(&count);
    if (!classes) return;
    for (unsigned int i = 0; i < count; i++) {
        const char *name = class_getName(classes[i]);
        if (!name || !strstr(name, "AlertPresentationAssertion")) continue;
        Method dealloc = class_getInstanceMethod(classes[i], deallocSelector);
        if (!dealloc) continue;
        if (method_getImplementation(dealloc) == (IMP)MWKeepAssertionTokenAlive) continue;
        class_replaceMethod(classes[i], deallocSelector, (IMP)MWKeepAssertionTokenAlive, "v@:");
        NSLog(@"[gcguard] neutralised dealloc of %s", name);
    }
    free(classes);
}

static void MWGuardAssertionTokensSoon(void) {
    MWGuardAssertionTokens();
    dispatch_async(dispatch_get_main_queue(), ^{ MWGuardAssertionTokens(); });
    for (int64_t delay = 200; delay <= 3000; delay *= 4) {
        dispatch_after(dispatch_time(DISPATCH_TIME_NOW, delay * NSEC_PER_MSEC), dispatch_get_main_queue(), ^{
            MWGuardAssertionTokens();
        });
    }
}

static void MWGameControllerUIImageLoaded(const struct mach_header *header, intptr_t slide) {
    Dl_info info;
    if (dladdr(header, &info) && info.dli_fname && strstr(info.dli_fname, "GameControllerUI")) {
        NSLog(@"[gcguard] GameControllerUI image added");
        MWGuardAssertionTokensSoon();
    }
}

__attribute__((constructor)) static void MWInstallAssertionGuard(void) {
    _dyld_register_func_for_add_image(MWGameControllerUIImageLoaded);
    MWGuardAssertionTokens();
}
