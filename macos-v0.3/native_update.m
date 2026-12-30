// Independent same-volume installer. No privilege elevation or user-data migration.
#import <Foundation/Foundation.h>
#include <stdio.h>
#include <signal.h>
#include <fcntl.h>
#include <sys/file.h>
#import <CommonCrypto/CommonDigest.h>
#include <sys/stat.h>
#include <unistd.h>

static BOOL same(NSString *path, struct stat original) {
    struct stat s;
    return !lstat(path.fileSystemRepresentation, &s) && S_ISDIR(s.st_mode)
        && s.st_dev == original.st_dev && s.st_ino == original.st_ino;
}

static BOOL moveNew(NSString *a, NSString *b) {
    const char *src = a.fileSystemRepresentation, *dst = b.fileSystemRepresentation;
    if (!renamex_np(src, dst, RENAME_EXCL)) return YES;
    if (errno != ENOTSUP && errno != EINVAL && errno != ENOSYS) { perror("exclusive move"); return NO; }
    // FSKit exFAT lacks RENAME_EXCL. Reserve an empty directory exclusively.
    // POSIX directory rename cannot replace another file or populated folder.
    if (mkdir(dst,0700)) return NO;
    struct stat placeholder;
    if (lstat(dst,&placeholder)) return NO;
    if (!rename(src,dst)) return YES;
    perror("reserved move");
    if (same(b,placeholder)) rmdir(dst);
    return NO;
}

static NSString *hexDigest(CC_SHA256_CTX *hash) {
    unsigned char bytes[CC_SHA256_DIGEST_LENGTH];
    CC_SHA256_Final(bytes,hash);
    NSMutableString *hex = [NSMutableString new];
    for (size_t i=0;i<sizeof(bytes);++i) [hex appendFormat:@"%02x",bytes[i]];
    return hex;
}

static NSString *installID(NSString *app) {
    NSData *path = [app.precomposedStringWithCanonicalMapping.lowercaseString dataUsingEncoding:NSUTF8StringEncoding];
    CC_SHA256_CTX hash;
    CC_SHA256_Init(&hash);
    CC_SHA256_Update(&hash,path.bytes,(CC_LONG)path.length);
    return hexDigest(&hash);
}

// Only the small, signed outer bundle belongs to the updater. Never descend
// into unknown directories or follow links, including a replaced parent.
static int openChild(int base, NSString *relative) {
    int fd=dup(base);
    for (NSString *part in relative.pathComponents) {
        if (fd < 0) break;
        int next=openat(fd,part.fileSystemRepresentation,O_DIRECTORY|O_NOFOLLOW|O_RDONLY|O_CLOEXEC);
        close(fd);
        fd=next;
    }
    return fd;
}

static NSString *fileDigest(int dir, NSString *name) {
    int fd=openat(dir,name.fileSystemRepresentation,O_RDONLY|O_NOFOLLOW|O_CLOEXEC|O_NONBLOCK);
    if (fd<0) return nil;
    struct stat st;
    if (fstat(fd,&st) || !S_ISREG(st.st_mode) || st.st_nlink>1) { close(fd); return nil; }
    CC_SHA256_CTX hash;
    CC_SHA256_Init(&hash);
    unsigned char buffer[65536];
    ssize_t size;
    while ((size=read(fd,buffer,sizeof(buffer)))>0) CC_SHA256_Update(&hash,buffer,(CC_LONG)size);
    close(fd);
    return size==0 ? hexDigest(&hash) : nil;
}

static NSArray *bundleFolders(void) {
    return @[@"", @"Contents", @"Contents/MacOS", @"Contents/Resources", @"Contents/_CodeSignature"];
}

static NSDictionary *inventory(NSString *bundle) {
    int root=open(bundle.fileSystemRepresentation,O_RDONLY|O_NOFOLLOW|O_DIRECTORY|O_CLOEXEC);
    if (root<0) return nil;
    NSMutableDictionary *files=[NSMutableDictionary new];
    NSSet *allowed=[NSSet setWithArray:@[@"Contents/Info.plist", @"Contents/PkgInfo",
        @"Contents/MacOS/MusicWorkbench", @"Contents/MacOS/UpdateHelper",
        @"Contents/Resources/WorkbenchRuntime.dmg", @"Contents/_CodeSignature/CodeResources"]];
    BOOL ok=YES;
    for (NSString *folder in bundleFolders()) {
        int dir=openChild(root,folder);
        if (dir<0) { ok=NO; break; }
        NSArray *names=[NSFileManager.defaultManager contentsOfDirectoryAtPath:
            [bundle stringByAppendingPathComponent:folder] error:NULL];
        if (!names) ok=NO;
        for (NSString *name in names) {
            NSString *path=[folder stringByAppendingPathComponent:name];
            if ([bundleFolders() containsObject:path]) continue;
            if (![allowed containsObject:path] &&
                !([folder isEqual:@"Contents/Resources"] && [name.pathExtension isEqual:@"icns"])) {
                ok=NO; break;
            }
            NSString *sha=fileDigest(dir,name);
            if (!sha) { ok=NO; break; }
            files[path]=sha;
        }
        close(dir);
        if (!ok) break;
    }
    close(root);
    return ok && files[@"Contents/Info.plist"] && files[@"Contents/MacOS/MusicWorkbench"]
        && files[@"Contents/MacOS/UpdateHelper"] && files[@"Contents/Resources/WorkbenchRuntime.dmg"]
        && files[@"Contents/_CodeSignature/CodeResources"] ? files : nil;
}

static void prunePrevious(NSString *app, NSString *currentStage, NSDictionary *prior) {
    NSString *folder=prior[@"stage"], *name=prior[@"name"];
    if (![prior[@"app"] isEqual:app] || ![folder isKindOfClass:NSString.class] ||
        ![folder hasPrefix:@".mwb-update-"] || ![folder isEqual:folder.lastPathComponent] ||
        ![@[@"previous.app",@"MusicWorkbench.app"] containsObject:name ?: @""]) return;
    NSString *stage=[app.stringByDeletingLastPathComponent stringByAppendingPathComponent:folder];
    NSString *old=[stage stringByAppendingPathComponent:name];
    struct stat st;
    if ([stage isEqual:currentStage] || lstat(stage.fileSystemRepresentation,&st) ||
        !S_ISDIR(st.st_mode) || st.st_uid!=geteuid()) return;
    NSArray *names=[NSFileManager.defaultManager contentsOfDirectoryAtPath:stage error:NULL];
    if (names.count!=1 || ![names.firstObject isEqual:name]) return;
    NSDictionary *files=inventory(old);
    if (!files || ![files isEqual:prior[@"files"]]) return;
    int parent=open(stage.fileSystemRepresentation,O_RDONLY|O_NOFOLLOW|O_DIRECTORY|O_CLOEXEC);
    if (parent<0) return;
    int root=openChild(parent,name);
    BOOL ok=root>=0;
    for (NSString *path in files) {
        if (!ok) break;
        int dir=openChild(root,path.stringByDeletingLastPathComponent);
        if (dir<0) { ok=NO; break; }
        if (![fileDigest(dir,path.lastPathComponent) isEqual:files[path]] ||
            unlinkat(dir,path.lastPathComponent.fileSystemRepresentation,0)) ok=NO;
        close(dir);
    }
    for (NSString *dir in bundleFolders().reverseObjectEnumerator) {
        if (!ok || !dir.length) break;
        int fd=openChild(root,dir.stringByDeletingLastPathComponent);
        if (fd<0) { ok=NO; break; }
        if (unlinkat(fd,dir.lastPathComponent.fileSystemRepresentation,AT_REMOVEDIR)) ok=NO;
        close(fd);
    }
    if (root>=0) close(root);
    if (ok && !unlinkat(parent,name.fileSystemRepresentation,AT_REMOVEDIR) && same(stage,st))
        rmdir(stage.fileSystemRepresentation);
    close(parent);
}

static void retainPrevious(NSString *app, NSString *stage, NSString *old, NSString *receipt, NSDictionary *before) {
    // Never delete any backup if the just-created one cannot be verified.
    if (!before || ![inventory(old) isEqual:before]) return;
    struct stat s;
    if (!lstat(receipt.fileSystemRepresentation,&s) &&
        (!S_ISREG(s.st_mode) || s.st_nlink>1 || s.st_size>32768 || s.st_uid!=geteuid())) return;
    NSDictionary *prior=[NSDictionary dictionaryWithContentsOfFile:receipt];
    NSDictionary *record=@{@"app":app,@"stage":stage.lastPathComponent,@"name":old.lastPathComponent,@"files":before};
    if ([record writeToFile:receipt atomically:YES] && prior) prunePrevious(app,stage,prior);
}

static NSTask *launch(NSString *app, NSString *token) {
    NSTask *task = [NSTask new];
    task.executableURL = [NSURL fileURLWithPath:[app stringByAppendingPathComponent:@"Contents/MacOS/MusicWorkbench"]];
    NSMutableDictionary *env = [NSProcessInfo.processInfo.environment mutableCopy];
    if (token) env[@"MUSIC_WORKBENCH_RESTART_TOKEN"] = token;
    else env[@"MUSIC_WORKBENCH_UPDATE_FAILED"] = @"1";
    task.environment = env;
    return [task launchAndReturnError:nil] ? task : nil;
}

int main(int argc, char **argv) {
    @autoreleasepool {
        if (argc != 5) return 2;
        NSString *app = @(argv[1]), *stage = @(argv[2]), *root = @(argv[3]);
        pid_t parent = atoi(argv[4]);
        NSString *next = [stage stringByAppendingPathComponent:@"MusicWorkbench.app"];
        NSString *old = [stage stringByAppendingPathComponent:@"previous.app"];
        struct stat a,b,d;
        if (parent <= 1 || ![app.pathExtension isEqual:@"app"] ||
            ![stage.stringByDeletingLastPathComponent isEqual:app.stringByDeletingLastPathComponent] ||
            ![stage.lastPathComponent hasPrefix:@".mwb-update-"] ||
            !app.isAbsolutePath || !root.isAbsolutePath || !stage.isAbsolutePath ||
            lstat(stage.fileSystemRepresentation,&d) || !S_ISDIR(d.st_mode) ||
            lstat(app.fileSystemRepresentation,&a) || !S_ISDIR(a.st_mode) ||
            lstat(next.fileSystemRepresentation,&b) || !S_ISDIR(b.st_mode) || a.st_dev!=b.st_dev) return 3;
        NSString *key=[root stringByAppendingPathComponent:[@".mwb-update-" stringByAppendingString:installID(app)]];
        int lock=open([key stringByAppendingString:@".lock"].fileSystemRepresentation,
                      O_RDWR|O_CREAT|O_NOFOLLOW|O_CLOEXEC,0600);
        if (lock<0 || flock(lock,LOCK_EX|LOCK_NB)) return 13;
        // The GUI sends permission only after safe shutdown has completed.
        if (getchar() != 'Y') return 4;
        for (int i=0; i<600 && kill(parent,0)==0; ++i) usleep(100000);
        if (kill(parent,0)==0 || !same(app,a) || !same(next,b)) return 5;
        NSDictionary *before=inventory(app);
        BOOL swapped = renamex_np(app.fileSystemRepresentation,next.fileSystemRepresentation,RENAME_SWAP)==0;
        if (swapped) old = next;
        else {
            if (!moveNew(app,old)) { launch(app,nil); return 6; }
            if (!moveNew(next,app)) {
                if (same(old,a) && moveNew(old,app)) launch(app,nil);
                return 7;
            }
        }
        NSString *token = NSUUID.UUID.UUIDString;
        NSString *marker = [root stringByAppendingPathComponent:[@".ready-" stringByAppendingString:token]];
        NSFileManager *fm = NSFileManager.defaultManager;
        NSTask *child = launch(app,token);
        for (int i=0; i<900 && child.running; ++i) {
            if ([fm fileExistsAtPath:marker]) {
                [fm removeItemAtPath:marker error:nil];
                if (same(old,a) && same(stage,d))
                    retainPrevious(app,stage,old,[key stringByAppendingString:@".plist"],before);
                return 0;
            }
            usleep(100000);
        }
        if (child.running) {
            [child terminate];
            for (int i=0;i<50 && child.running;++i) usleep(100000);
            if (child.running) return 8;
        }
        if (!same(old,a) || !same(app,b)) return 9;
        if (swapped) {
            if (renamex_np(app.fileSystemRepresentation,old.fileSystemRepresentation,RENAME_SWAP)) return 10;
        } else if (!moveNew(app,next) || !moveNew(old,app)) return 11;
        launch(app,nil);
        return 12;
    }
}
