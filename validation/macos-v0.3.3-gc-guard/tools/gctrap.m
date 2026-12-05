// Minimal reproducer for the GameControllerUI AlertPresentationAssertion dealloc trap.
//
// usage: gctrap <mode>
//   mode:
//     autorelease      - create an assertion, autorelease it, drain the pool (what the app does)
//     release          - create an assertion and release it immediately
//     invalidate-first - call -invalidate before releasing
//     retain           - keep a strong reference so dealloc never runs (candidate mitigation)
//     session          - create a GCUINavigationSession, acquire an alert presentation assertion
//                        from it, invalidate the session, then autorelease the assertion
#import <Foundation/Foundation.h>
#import <objc/runtime.h>
#import <mach-o/dyld.h>
#import <dlfcn.h>
#import <stdio.h>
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

static Class findSessionClass(void) {
    unsigned int count = 0;
    Class *classes = objc_copyClassList(&count);
    Class found = nil;
    for (unsigned int i = 0; i < count; i++) {
        const char *name = class_getName(classes[i]);
        if (name && strcmp(name, "GCUINavigationSession") == 0) { found = classes[i]; break; }
    }
    free(classes);
    return found;
}

int main(int argc, char **argv) {
    const char *mode = argc > 1 ? argv[1] : "autorelease";
    @autoreleasepool {
        void *h = dlopen("/System/Library/PrivateFrameworks/GameControllerUI.framework/GameControllerUI", RTLD_LAZY | RTLD_LOCAL);
        if (!h) { printf("dlopen failed: %s\n", dlerror()); return 2; }
        Class assertion = findAssertionClass();
        if (!assertion) { printf("assertion class not found\n"); return 3; }
        printf("mode=%s class=%s\n", mode, class_getName(assertion));

        if (strcmp(mode, "session") == 0) {
            Class session = findSessionClass();
            if (!session) { printf("session class not found\n"); return 4; }
            id s = [[session alloc] init];
            printf("session=%p\n", s);
            id token = nil;
            if ([s respondsToSelector:@selector(acquireAlertPresentationAssertion:)]) {
                token = [s performSelector:@selector(acquireAlertPresentationAssertion:) withObject:nil];
            }
            printf("assertion token=%p class=%s\n", token, token ? class_getName([token class]) : "nil");
            [s invalidate];
            printf("session invalidated, releasing token into the pool\n");
            [token autorelease];
            return 0;
        }

        id obj = [[assertion alloc] init];
        printf("created %p (%s)\n", obj, class_getName([obj class]));
        if (strcmp(mode, "autorelease") == 0) {
            [obj autorelease];
            printf("autoreleased; draining pool now\n");
        } else if (strcmp(mode, "release") == 0) {
            printf("releasing now\n");
            [obj release];
        } else if (strcmp(mode, "invalidate-first") == 0) {
            printf("calling invalidate, then releasing\n");
            [obj invalidate];
            [obj release];
        } else if (strcmp(mode, "retain") == 0) {
            printf("retaining forever, no dealloc\n");
            [obj retain];
        } else {
            printf("unknown mode\n");
            return 5;
        }
    }
    printf("survived mode=%s\n", mode);
    return 0;
}
