// Independent same-volume installer. No privilege elevation or user-data migration.
#import <Foundation/Foundation.h>
#include <stdio.h>
#include <signal.h>
#include <fcntl.h>
#include <sys/file.h>
#import "native_update_record.h"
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
    return [task launchAndReturnError:NULL] ? task : nil;
}

// The lock is held until the new GUI acknowledges startup or a verified
// rollback finishes. No path is replaced before its recovery record exists.
static BOOL beginPending(NSString *path, NSDictionary *record) {
    NSData *body=serializeRecord(record);
    if (!body || !absent(path)) return NO;
    NSData *data=serializeRecord(@{@"body":body,@"sha256":digestData(body)});
    NSString *tmp=[path stringByAppendingFormat:@".%@", NSUUID.UUID.UUIDString];
    int fd=open(tmp.fileSystemRepresentation,O_WRONLY|O_CREAT|O_EXCL|O_NOFOLLOW|O_CLOEXEC,0600);
    if (fd<0) return NO;
    BOOL ok=data && data.length<=32768 && write(fd,data.bytes,data.length)==(ssize_t)data.length && !fsync(fd);
    close(fd);
    if (ok && renamex_np(tmp.fileSystemRepresentation,path.fileSystemRepresentation,RENAME_EXCL)) {
        // Some exFAT drivers lack exclusive rename. Never overwrite another record.
        ok=(errno==ENOTSUP || errno==EINVAL || errno==ENOSYS) &&
            [data writeToFile:path options:NSDataWritingWithoutOverwriting error:NULL];
    }
    unlink(tmp.fileSystemRepresentation);
    return ok && [readPending(path) isEqual:record];
}

static BOOL finishPending(NSString *path, NSDictionary *record) {
    return [readPending(path) isEqual:record] && !unlink(path.fileSystemRepresentation);
}

#ifdef MW_UPDATE_TEST
static void checkpoint(const char *point) {
    const char *stop=getenv("MW_STOP_AT");
    if (stop && !strcmp(point,stop)) _exit(77);
}
#define TRY_SWAP (!getenv("MW_TWO_MOVES"))
#else
#define checkpoint(point) ((void)0)
#define TRY_SWAP YES
#endif

// Recovery consumes only an exact previous bundle. At the non-atomic exFAT
// gap both copies live in the private staging folder. Neither is discarded.
static BOOL restore(NSString *app, NSString *pending, NSDictionary *record) {
    if (!record || ![record[@"app"] isEqual:app] || ![readPending(pending) isEqual:record]) return NO;
    NSDictionary *before=record[@"before"], *after=record[@"after"];
    NSDictionary *current=inventory(app);
    if (![current isEqual:before]) {
        NSString *stage=[app.stringByDeletingLastPathComponent stringByAppendingPathComponent:record[@"stage"]];
        NSString *next=[stage stringByAppendingPathComponent:@"MusicWorkbench.app"];
        NSString *old=[stage stringByAppendingPathComponent:@"previous.app"];
        struct stat d;
        if (lstat(stage.fileSystemRepresentation,&d) || !S_ISDIR(d.st_mode) || d.st_uid!=geteuid()) return NO;
        BOOL swapped=absent(old);
        if (swapped) old=next;
        if (![inventory(old) isEqual:before] || !same(stage,d)) return NO;
        if (absent(app)) {
            if (swapped || ![inventory(next) isEqual:after] || !moveNew(old,app)) return NO;
        } else {
            if (![current isEqual:after]) return NO;
            if (swapped) {
                if (renamex_np(app.fileSystemRepresentation,old.fileSystemRepresentation,RENAME_SWAP)) return NO;
            } else {
                if (!moveNew(app,next)) return NO;
                checkpoint("rollback-gap");
                if (!same(stage,d) || !moveNew(old,app)) return NO;
            }
        }
        checkpoint("restored");
        if (![inventory(app) isEqual:before]) return NO;
    }
    return finishPending(pending,record);
}

int main(int argc, char **argv) {
    @autoreleasepool {
#ifdef MW_UPDATE_TEST
        if (argc==4 && !strcmp(argv[1],"--target")) {
            NSString *target=recoveryTarget(@(argv[2]),@(argv[3]));
            if (!target) return 1;
            puts(target.UTF8String);
            return 0;
        }
#endif
        if (argc==4 && !strcmp(argv[1],"--check")) {
            NSString *app=@(argv[2]), *stage=@(argv[3]);
            return inventory(app) && inventory([stage stringByAppendingPathComponent:@"MusicWorkbench.app"]) ? 0 : 15;
        }
        BOOL recovery=argc==4 && !strcmp(argv[1],"--recover");
        if (!recovery && argc!=5) return 2;
        NSString *app=@(argv[recovery ? 2 : 1]), *root=@(argv[3]);
        if (![app.pathExtension isEqual:@"app"] || !app.isAbsolutePath || !root.isAbsolutePath) return 3;
        NSString *key=updateKey(app,root);
        NSString *pending=[key stringByAppendingString:@".pending"];
        int lock=updateLock(key);
        if (lock<0) return 13;
        if (recovery) return restore(app,pending,readPending(pending)) ? 0 : 14;
        // A second update must never replace an unresolved transaction.
        if (!absent(pending)) return 14;
        NSString *stage=@(argv[2]);
        pid_t parent=atoi(argv[4]);
        NSString *next=[stage stringByAppendingPathComponent:@"MusicWorkbench.app"];
        NSString *old=[stage stringByAppendingPathComponent:@"previous.app"];
        struct stat a,b,d;
        if (parent<=1 || ![stage.stringByDeletingLastPathComponent isEqual:app.stringByDeletingLastPathComponent] ||
            !validStageName(stage.lastPathComponent) || !absent(old) ||
            lstat(stage.fileSystemRepresentation,&d) || !S_ISDIR(d.st_mode) || d.st_uid!=geteuid() ||
            lstat(app.fileSystemRepresentation,&a) || !S_ISDIR(a.st_mode) ||
            lstat(next.fileSystemRepresentation,&b) || !S_ISDIR(b.st_mode) || a.st_dev!=b.st_dev) return 3;
        if (getchar()!='Y') return 4;
        for (int i=0;i<600 && kill(parent,0)==0;++i) usleep(100000);
        if (kill(parent,0)==0 || !same(app,a) || !same(stage,d) || !same(next,b)) return 5;
        NSDictionary *before=inventory(app), *after=inventory(next);
        NSString *token=NSUUID.UUID.UUIDString;
        if (!before || !after || !same(stage,d) || !same(app,a) || !same(next,b)) return 15;
        NSDictionary *record=@{@"schema":@1,@"app":app,@"stage":stage.lastPathComponent,
                               @"before":before,@"after":after,@"token":token};
        if (!beginPending(pending,record)) return 15;
        checkpoint("prepared");
        BOOL swapped=TRY_SWAP && !renamex_np(app.fileSystemRepresentation,next.fileSystemRepresentation,RENAME_SWAP);
        if (swapped) old=next;
        else {
            if (!moveNew(app,old)) {
                if (restore(app,pending,record)) launch(app,nil);
                return 6;
            }
            checkpoint("install-gap");
            if (!moveNew(next,app)) {
                if (restore(app,pending,record)) launch(app,nil);
                return 7;
            }
        }
        checkpoint("installed");
        if (!same(stage,d) || ![inventory(app) isEqual:after]) return 9;
        NSString *marker=[root stringByAppendingPathComponent:[@".ready-" stringByAppendingString:token]];
        NSTask *child=launch(app,token);
        for (int i=0;i<900 && child.running;++i) {
            if (!absent(marker)) {
                struct stat ready;
                if (lstat(marker.fileSystemRepresentation,&ready) || !S_ISREG(ready.st_mode) ||
                    ready.st_nlink!=1 || ready.st_uid!=geteuid() || ready.st_size) return 9;
                unlink(marker.fileSystemRepresentation);
                if (!same(stage,d) || ![inventory(app) isEqual:after] || !finishPending(pending,record)) return 9;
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
        if (!same(stage,d) || !restore(app,pending,record)) return 9;
        launch(app,nil);
        return 12;
    }
}
