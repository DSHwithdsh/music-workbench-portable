// Construct a NEW, random, test-only item on a fresh hosted Mac. Never read,
// change or delete an existing item. Trust only the two verified test runtimes.
// This fixture is not linked into the application or distributed in a ZIP.
#define __STDC_WANT_LIB_EXT1__ 1
#include <string.h>
#import <Foundation/Foundation.h>
#import <Security/Security.h>

static int failed(OSStatus status) {
    if (status) fprintf(stderr, "Temporary Keychain fixture error (%d)\n", (int)status);
    return status != errSecSuccess;
}

int main(int argc, const char *argv[]) {
    @autoreleasepool {
        NSDictionary *env = NSProcessInfo.processInfo.environment;
        if (argc != 5 || ![env[@"RUNNER_ENVIRONMENT"] isEqual:@"github-hosted"] ||
            ![env[@"GITHUB_ACTIONS"] isEqual:@"true"] || ![env[@"RUNNER_TEMP"] length]) return 2;
        NSString *tmp = [env[@"RUNNER_TEMP"] stringByResolvingSymlinksInPath];
        NSString *file = [[NSString stringWithUTF8String:argv[1]] stringByResolvingSymlinksInPath];
        if (![file.lastPathComponent isEqual:@"qa.keychain-db"] ||
            ![file.stringByDeletingLastPathComponent.lastPathComponent hasPrefix:@"navidrome."] ||
            ![file.stringByDeletingLastPathComponent.stringByDeletingLastPathComponent isEqual:tmp]) return 3;
        if (![[NSString stringWithUTF8String:argv[2]] hasPrefix:@"MusicWorkbench:1:navidrome:"]) return 4;
        SecKeychainRef chain = NULL;
        if (failed(SecKeychainOpen(file.fileSystemRepresentation, &chain))) return 5;
        SecTrustedApplicationRef old = NULL, current = NULL;
        if (failed(SecTrustedApplicationCreateFromPath(argv[3], &old)) ||
            failed(SecTrustedApplicationCreateFromPath(argv[4], &current))) return 6;
        NSArray *runtimes = @[(__bridge id)old, (__bridge id)current];
        SecAccessRef access = NULL;
        if (failed(SecAccessCreate(CFSTR("Synthetic workbench migration"), (__bridge CFArrayRef)runtimes, &access))) return 7;
        char service[] = "io.github.dshwithdsh.musicworkbench.extensions";
        SecKeychainAttribute fields[] = {
            {kSecServiceItemAttr, (UInt32)strlen(service), service},
            {kSecAccountItemAttr, (UInt32)strlen(argv[2]), (void *)argv[2]},
        };
        SecKeychainAttributeList attributes = {2, fields};
        unsigned char key[32];
        if (failed(SecRandomCopyBytes(kSecRandomDefault, sizeof(key), key))) return 8;
        OSStatus status = SecKeychainItemCreateFromContent(kSecGenericPasswordItemClass, &attributes,
                                            sizeof(key), key, chain, access, NULL);
        memset_s(key, sizeof(key), 0, sizeof(key));
        CFRelease(access);
        CFRelease(current);
        CFRelease(old);
        CFRelease(chain);
        return failed(status);
    }
}
