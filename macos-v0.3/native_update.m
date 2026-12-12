// Independent same-volume installer. No privilege elevation or user-data migration.
#import <Foundation/Foundation.h>
#include <stdio.h>
#include <signal.h>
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
        struct stat a,b;
        if (parent <= 1 || ![app.pathExtension isEqual:@"app"] ||
            ![stage.stringByDeletingLastPathComponent isEqual:app.stringByDeletingLastPathComponent] ||
            ![stage.lastPathComponent hasPrefix:@".mwb-update-"] ||
            lstat(app.fileSystemRepresentation,&a) || lstat(next.fileSystemRepresentation,&b)) return 3;
        // The GUI sends permission only after safe shutdown has completed.
        if (getchar() != 'Y') return 4;
        for (int i=0; i<600 && kill(parent,0)==0; ++i) usleep(100000);
        if (kill(parent,0)==0 || !same(app,a) || !same(next,b)) return 5;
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
                if (same(old,a)) [fm removeItemAtPath:old error:nil];
                rmdir(stage.fileSystemRepresentation);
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
