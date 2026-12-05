// Diagnostic helper injected with DYLD_INSERT_LIBRARIES. It recreates the framework side of the
// observed crash with the same shape: GameControllerUI is loaded, an AlertPresentationAssertion
// token is created and handed to an autorelease pool, and the pool that finally releases it
// drains about 1.5 s later - which is what the real sequence does when a controller connects
// while the app is frontmost and the app then loses focus.
//
// This is not a substitute for a real controller connection: it isolates the failing deinit so
// the original and the candidate package can be compared with an identical trigger.
//
// Build: clang -dynamiclib -arch arm64 -mmacosx-version-min=13.0 -O2 -framework Foundation \
//              -o libsynth.dylib synth_trigger.m && codesign --force --sign - libsynth.dylib
// Use:   open --env DYLD_INSERT_LIBRARIES=/path/libsynth.dylib \
//             --env MUSIC_WORKBENCH_SYNTHETIC_DELAY=20 App.app
#import <Foundation/Foundation.h>
#import <objc/runtime.h>
#import <dlfcn.h>
#import <stdio.h>
#import <stdlib.h>
#import <string.h>

static Class findAssertionClass(void) {
    unsigned int count = 0;
    Class *classes = objc_copyClassList(&count);
    Class found = nil;
    for (unsigned int i = 0; i < count; i++) {
        const char *name = class_getName(classes[i]);
        if (name && strstr(name, "AlertPresentationAssertion")) { found = classes[i]; break; }
    }
    free(classes);
    return found;
}

static void fire(void) {
    if (!dlopen("/System/Library/PrivateFrameworks/GameControllerUI.framework/GameControllerUI", RTLD_LAZY | RTLD_LOCAL)) {
        NSLog(@"[synth] GameControllerUI unavailable: %s", dlerror());
        return;
    }
    Class cls = findAssertionClass();
    if (!cls) { NSLog(@"[synth] assertion class not found"); return; }
    id token = [[cls alloc] init];
    NSLog(@"[synth] token %p of %s created", token, class_getName(cls));
    // Hold one reference of our own across the pool that is current right now, so the token
    // survives until the pool that drains 1.5 s later releases the last reference.
    [token retain];
    [token autorelease];
    dispatch_after(dispatch_time(DISPATCH_TIME_NOW, (int64_t)(1.5 * NSEC_PER_SEC)), dispatch_get_main_queue(), ^{
        NSLog(@"[synth] handing the token to the pool that drains next");
        [token autorelease];
    });
}

__attribute__((constructor)) static void install(void) {
    // Only the inner runtime GUI carries MUSIC_WORKBENCH_LAUNCHER; the launcher, the monitor
    // process and hdiutil do not, so nothing happens in them.
    if (getenv("MUSIC_WORKBENCH_LAUNCHER") == NULL) return;
    const char *delay = getenv("MUSIC_WORKBENCH_SYNTHETIC_DELAY");
    long long seconds = delay ? atoll(delay) : 20;
    NSLog(@"[synth] armed in the runtime app, firing in %lld s", seconds);
    dispatch_after(dispatch_time(DISPATCH_TIME_NOW, (int64_t)(seconds * NSEC_PER_SEC)), dispatch_get_main_queue(), ^{
        fire();
    });
}
