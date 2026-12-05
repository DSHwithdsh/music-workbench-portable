// Isolated check of the trigger shape used by libsynth.dylib: token created right after
// dlopen, last reference released by a pool that drains 1.5 s later.
// Build twice: without and with the guard source compiled in.
#import <Foundation/Foundation.h>
#import <objc/runtime.h>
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

int main(int argc, char **argv) {
    @autoreleasepool {
        if (!dlopen("/System/Library/PrivateFrameworks/GameControllerUI.framework/GameControllerUI", RTLD_LAZY | RTLD_LOCAL)) {
            printf("dlopen failed\n"); return 2;
        }
        Class cls = findAssertionClass();
        if (!cls) { printf("class not found\n"); return 3; }
        id token = [[cls alloc] init];
        [token retain];
        [token autorelease];
        printf("token %p handed to the pool that drains in 1.5 s\n", token);
        dispatch_after(dispatch_time(DISPATCH_TIME_NOW, (int64_t)(1.5 * NSEC_PER_SEC)), dispatch_get_main_queue(), ^{
            printf("second pool now holds the last reference\n");
            fflush(stdout);
            [token autorelease];
        });
        NSDate *deadline = [NSDate dateWithTimeIntervalSinceNow:4.0];
        while ([deadline timeIntervalSinceNow] > 0) {
            [[NSRunLoop currentRunLoop] runMode:NSDefaultRunLoopMode beforeDate:[NSDate dateWithTimeIntervalSinceNow:0.1]];
        }
    }
    printf("survived\n");
    return 0;
}
