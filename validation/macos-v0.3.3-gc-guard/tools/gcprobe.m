// Introspect the private GameControllerUI framework: classes, methods, strings, and the
// disassembly bytes around the crash offset reported in the MusicWorkbench crash reports.
#import <Foundation/Foundation.h>
#import <objc/runtime.h>
#import <dlfcn.h>
#import <mach-o/loader.h>
#import <mach-o/getsect.h>
#import <mach-o/dyld.h>
#import <stdio.h>
#import <string.h>

static int containsAny(NSString *s, NSArray<NSString *> *keys) {
    for (NSString *k in keys) {
        if ([s rangeOfString:k options:NSCaseInsensitiveSearch].location != NSNotFound) return 1;
    }
    return 0;
}

int main(int argc, char **argv) {
    @autoreleasepool {
        void *handle = dlopen("/System/Library/PrivateFrameworks/GameControllerUI.framework/GameControllerUI", RTLD_LAZY | RTLD_LOCAL);
        if (!handle) {
            printf("dlopen failed: %s\n", dlerror());
            return 1;
        }
        const struct mach_header_64 *mh = NULL;
        const char *imagePath = NULL;
        for (uint32_t i = 0; i < _dyld_image_count(); i++) {
            const char *name = _dyld_get_image_name(i);
            if (name && strstr(name, "GameControllerUI")) {
                mh = (const struct mach_header_64 *)_dyld_get_image_header(i);
                imagePath = name;
                break;
            }
        }
        if (!mh) { printf("image not found after dlopen\n"); return 1; }
        const char *info_dli_fname = imagePath;
        printf("== GameControllerUI loaded at %p (path %s)\n", (void *)mh, imagePath);

        // --- class dump -------------------------------------------------------
        unsigned int count = 0;
        const char **names = objc_copyClassNamesForImage(info_dli_fname, &count);
        printf("== %u ObjC classes in image\n", count);
        NSArray<NSString *> *keys = @[@"Alert", @"Assertion", @"Session", @"Presentation", @"Overlay", @"Exempt", @"Home", @"Navigate", @"Navigation"];
        NSMutableArray<NSString *> *sorted = [NSMutableArray array];
        for (unsigned int i = 0; i < count; i++) sorted[i] = [NSString stringWithUTF8String:names[i]];
        [sorted sortUsingSelector:@selector(compare:)];
        for (NSString *name in sorted) {
            Class cls = NSClassFromString(name);
            if (!cls) continue;
            BOOL interesting = containsAny(name, keys);
            unsigned int mcount = 0;
            Method *methods = class_copyMethodList(cls, &mcount);
            NSMutableArray<NSString *> *mnames = [NSMutableArray array];
            for (unsigned int m = 0; m < mcount; m++) {
                NSString *mn = NSStringFromSelector(method_getName(methods[m]));
                [mnames addObject:mn];
                if (containsAny(mn, keys)) interesting = YES;
            }
            free(methods);
            if (!interesting) continue;
            printf("\n@interface %s : %s\n", name.UTF8String, class_getSuperclass(cls) ? class_getName(class_getSuperclass(cls)) : "nil");
            for (NSString *mn in mnames) printf("  - %s\n", mn.UTF8String);
            unsigned int ccount = 0;
            Method *cmethods = class_copyMethodList(object_getClass(cls), &ccount);
            for (unsigned int m = 0; m < ccount; m++) {
                NSString *mn = NSStringFromSelector(method_getName(cmethods[m]));
                if (containsAny(mn, keys) || containsAny(name, keys)) printf("  + %s\n", mn.UTF8String);
            }
            free(cmethods);
        }
        free(names);

        // --- string dump ------------------------------------------------------
        unsigned long size = 0;
        const uint8_t *cstr = getsectiondata(mh, "__TEXT", "__cstring", &size);
        if (cstr && size) {
            printf("\n== __cstring entries (%lu bytes), keyword filtered\n", size);
            NSArray<NSString *> *skeys = @[@"alert", @"assert", @"session", @"present", @"overlay", @"exempt", @"home button", @"controller", @"invalid", @"dealloc", @"retain", @"release"];
            const uint8_t *p = cstr, *end = cstr + size;
            while (p < end) {
                size_t len = strlen((const char *)p);
                if (len > 3 && len < 400) {
                    NSString *s = [[NSString alloc] initWithBytes:p length:len encoding:NSUTF8StringEncoding];
                    if (s && containsAny(s, skeys)) printf("  \"%s\"\n", s.UTF8String);
                }
                p += len + 1;
            }
        }
        unsigned long msize = 0;
        const uint8_t *mstr = getsectiondata(mh, "__TEXT", "__objc_methname", &msize);
        if (mstr && msize) {
            printf("\n== __objc_methname entries (%lu bytes), keyword filtered\n", msize);
            NSArray<NSString *> *skeys = @[@"alert", @"assert", @"present", @"overlay", @"exempt", @"invalid", @"session"];
            const uint8_t *p = mstr, *end = mstr + msize;
            while (p < end) {
                size_t len = strlen((const char *)p);
                if (len > 3 && len < 200) {
                    NSString *s = [[NSString alloc] initWithBytes:p length:len encoding:NSUTF8StringEncoding];
                    if (s && containsAny(s, skeys)) printf("  %s\n", s.UTF8String);
                }
                p += len + 1;
            }
        }
        printf("\n== base=%p crash offset 0xd15c -> %p\n", (void *)mh, (void *)((uintptr_t)mh + 0xd15c));
        if (argc > 1 && strcmp(argv[1], "--hold") == 0) {
            printf("holding for %s seconds\n", argv[2] ? argv[2] : "60");
            sleep(argv[2] ? atoi(argv[2]) : 60);
        }
    }
    return 0;
}
