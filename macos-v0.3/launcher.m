// The exFAT-friendly outer app holds a signed runtime on a read-only disk image.
#import <AppKit/AppKit.h>
#import <Security/Security.h>
#import "native_update_record.h"
#include <fcntl.h>
#include <limits.h>
#include <spawn.h>
#include <sys/event.h>
#include <sys/file.h>
#include <sys/mount.h>
#include <sys/stat.h>
#include <unistd.h>
#include <crt_externs.h>

static NSString *const monitorFlag = @"--musicworkbench-runtime-lease";
static const int monitorLease = 7;

__attribute__((noreturn)) static void fail(NSString *reason) {
    @throw [NSException exceptionWithName:@"WorkbenchLauncher" reason:reason userInfo:nil];
}

static void makePrivateDirectory(NSString *path) {
    const char *name = path.fileSystemRepresentation;
    struct stat s;
    if ((mkdir(name, 0700) && errno != EEXIST) || lstat(name, &s) ||
        !S_ISDIR(s.st_mode) || s.st_uid != getuid() || (s.st_mode & 0077)) {
        fail(@"无法创建本机专用的工作台挂载目录。");
    }
}

static NSString *stateRoot(void) {
    char temp[PATH_MAX];
    size_t len = confstr(_CS_DARWIN_USER_TEMP_DIR, temp, sizeof(temp));
    if (!len || len > sizeof(temp)) fail(@"无法定位本机用户临时目录。");
    return [[[NSString stringWithUTF8String:temp] stringByAppendingPathComponent:@"MusicWorkbench-mounts"]
             stringByResolvingSymlinksInPath];
}

static int lockFile(NSString *state, NSString *name, int mode) {
    NSString *path = [state stringByAppendingPathComponent:name];
    int fd = open(path.fileSystemRepresentation, O_RDWR | O_CREAT | O_CLOEXEC | O_NOFOLLOW, 0600);
    struct stat s;
    if (fd < 0 || fstat(fd, &s) || !S_ISREG(s.st_mode) || s.st_uid != getuid() ||
        (s.st_mode & 0077) || flock(fd, mode)) {
        if (fd >= 0) close(fd);
        fail(@"无法锁定工作台挂载目录。");
    }
    return fd;
}

// Called under the per-install control lock. Only GUI launches share this
// channel. Its reader dies with the original window, even after an abrupt exit.
static BOOL prepareGUI(NSString *state, BOOL allowForward) {
    NSString *fifo = [state stringByAppendingPathComponent:@"gui-reopen"];
    const char *path = fifo.fileSystemRepresentation;
    struct stat info;
    if ((mkfifo(path, 0600) && errno != EEXIST) || lstat(path, &info) ||
        !S_ISFIFO(info.st_mode) || info.st_uid != getuid() || (info.st_mode & 0077)) {
        fail(@"无法建立此安装位置的窗口恢复通道。");
    }
    int writer = open(path, O_WRONLY | O_NONBLOCK | O_NOFOLLOW | O_CLOEXEC);
    if (writer >= 0) {
        if (!allowForward) {
            close(writer);
            return NO;
        }
        if (fcntl(writer, F_SETNOSIGPIPE, 1) < 0) fail(@"无法保护窗口恢复通道。");
        ssize_t size;
        do { size = write(writer, "R", 1); } while (size < 0 && errno == EINTR);
        int error = errno;
        close(writer);
        // Full means previous reopen requests are already waiting on this GUI.
        if (size == 1 || (size < 0 && error == EAGAIN)) return YES;
        if (error != EPIPE) fail(@"无法通知现有工作台窗口。");
    } else if (errno != ENXIO) {
        fail(@"无法打开窗口恢复通道。");
    }
    // Keep a writer as well so the idle Tk reader never sees a permanent EOF.
    // This is the only descriptor intentionally inherited by the runtime GUI.
    int reader = open(path, O_RDWR | O_NONBLOCK | O_NOFOLLOW);
    if (reader < 0) fail(@"无法接收窗口恢复请求。");
    char value[32];
    snprintf(value, sizeof(value), "%d", reader);
    if (setenv("MUSIC_WORKBENCH_REOPEN_FD", value, 1)) fail(@"无法传递窗口恢复通道。");
    return NO;
}

static NSString *mountIdentity(NSString *mount) {
    struct statfs fs;
    struct stat mounted, parent, fsRoot;
    if (statfs(mount.fileSystemRepresentation, &fs) || !(fs.f_flags & MNT_RDONLY) ||
        lstat(mount.fileSystemRepresentation, &mounted) || !S_ISDIR(mounted.st_mode) ||
        stat(fs.f_mntonname, &fsRoot) || mounted.st_dev != fsRoot.st_dev || mounted.st_ino != fsRoot.st_ino ||
        stat(mount.stringByDeletingLastPathComponent.fileSystemRepresentation, &parent) ||
        mounted.st_dev == parent.st_dev) return nil;
    return [NSString stringWithFormat:@"%s:%08x:%08x", fs.f_mntfromname,
            (unsigned)fs.f_fsid.val[0], (unsigned)fs.f_fsid.val[1]];
}

static NSData *diskImageCommand(NSArray<NSString *> *args) {
    NSTask *task = [NSTask new];
    task.executableURL = [NSURL fileURLWithPath:@"/usr/bin/hdiutil"];
    task.arguments = args;
    task.standardInput = NSFileHandle.fileHandleWithNullDevice;
    NSPipe *out = [NSPipe pipe];
    task.standardOutput = out;
    FILE *errors = tmpfile();
    if (!errors) fail(@"无法记录磁盘映像的诊断信息。");
    @try {
        task.standardError = [[NSFileHandle alloc] initWithFileDescriptor:fileno(errors) closeOnDealloc:NO];
        NSError *error = nil;
        if (![task launchAndReturnError:&error]) fail(error.localizedDescription);
        NSData *data = [out.fileHandleForReading readDataToEndOfFile];
        [task waitUntilExit];
        if (task.terminationStatus != 0) {
            rewind(errors);
            char detail[2049] = {0};
            fread(detail, 1, sizeof(detail) - 1, errors);
            fail([NSString stringWithFormat:@"磁盘映像操作失败。 %@", [NSString stringWithUTF8String:detail] ?: @""]);
        }
        return data;
    } @finally {
        fclose(errors);
    }
}

static void verifyRuntime(NSString *app, NSString *uuid, NSString *cdhash) {
    NSDictionary *info = [NSDictionary dictionaryWithContentsOfFile:[app stringByAppendingPathComponent:@"Contents/Info.plist"]];
    if (![info[@"MusicWorkbenchRuntimeID"] isEqual:uuid]) fail(@"挂载的工作台运行库与当前安装包版本不一致。");
    SecStaticCodeRef code = NULL;
    SecRequirementRef expected = NULL;
    NSString *rule = [NSString stringWithFormat:@"cdhash H\"%@\"", cdhash];
    OSStatus status = SecStaticCodeCreateWithPath((__bridge CFURLRef)[NSURL fileURLWithPath:app], 0, &code);
    if (status == errSecSuccess) status = SecRequirementCreateWithString((__bridge CFStringRef)rule, 0, &expected);
    if (status == errSecSuccess) status = SecStaticCodeCheckValidity(code, kSecCSStrictValidate, expected);
    if (code) CFRelease(code);
    if (expected) CFRelease(expected);
    if (status != errSecSuccess) fail([NSString stringWithFormat:@"工作台运行库签名校验失败（%d）。", (int)status]);
}

static NSString *attachImage(NSString *image, NSString *mount) {
    makePrivateDirectory(mount);
    NSData *data = diskImageCommand(@[@"attach", @"-readonly", @"-nobrowse", @"-noautoopen",
                                     @"-plist", @"-mountpoint", mount, image]);
    NSDictionary *result = [NSPropertyListSerialization propertyListWithData:data options:0 format:NULL error:NULL];
    for (NSDictionary *entity in result[@"system-entities"]) {
        NSString *point = entity[@"mount-point"];
        if (point && [point.stringByResolvingSymlinksInPath isEqual:mount.stringByResolvingSymlinksInPath]) {
            NSString *identity = mountIdentity(mount);
            if (identity) return identity;
        }
    }
    fail(@"系统未将运行库只读挂载到工作台的专用目录。");
}

// Both an ownership receipt and the kernel's current filesystem identity must match.
// An unrelated image mounted on the same path must never be detached.
static void detachOwned(NSString *mount, NSString *receipt, NSString *identity) {
    for (int attempt = 0; attempt < 12; attempt++) {
        NSString *record = [NSString stringWithContentsOfFile:receipt encoding:NSUTF8StringEncoding error:NULL];
        if (!identity || ![record isEqual:identity] || ![mountIdentity(mount) isEqual:identity]) return;
        @try {
            diskImageCommand(@[@"detach", mount]);
            unlink(receipt.fileSystemRepresentation);
            return;
        } @catch (NSException *exception) {
            if (attempt == 11) fprintf(stderr, "%s\n", exception.reason.UTF8String);
            else usleep(250000);
        }
    }
}

static void waitForParent(pid_t parent) {
    if (getppid() != parent) return;
    int queue = kqueue();
    struct kevent change, event;
    EV_SET(&change, (uintptr_t)parent, EVFILT_PROC, EV_ADD | EV_ONESHOT, NOTE_EXIT, 0, NULL);
    if (queue >= 0 && kevent(queue, &change, 1, NULL, 0, NULL) == 0 && getppid() == parent) {
        while (kevent(queue, NULL, 0, &event, 1, NULL) < 0 && errno == EINTR) {}
    }
    if (queue >= 0) close(queue);
    while (getppid() == parent) sleep(1);
}

static int runMonitor(NSString *state, NSString *identity, pid_t parent) {
    if (![state.stringByDeletingLastPathComponent.stringByResolvingSymlinksInPath isEqual:stateRoot()]) return 1;
    makePrivateDirectory(state);
    NSString *leasePath = [state stringByAppendingPathComponent:@"leases"];
    struct stat passed, local;
    if (fstat(monitorLease, &passed) || lstat(leasePath.fileSystemRepresentation, &local) ||
        !S_ISREG(local.st_mode) || local.st_uid != getuid() || local.st_dev != passed.st_dev ||
        local.st_ino != passed.st_ino || parent < 2) return 1;
    waitForParent(parent);
    int control = lockFile(state, @"control", LOCK_EX);
    flock(monitorLease, LOCK_UN);
    if (flock(monitorLease, LOCK_EX | LOCK_NB) == 0) {
        detachOwned([state stringByAppendingPathComponent:@"volume"],
                    [state stringByAppendingPathComponent:@"receipt"], identity);
    }
    close(monitorLease);
    close(control);
    return 0;
}

static void startMonitor(NSString *launcher, NSString *state, NSString *identity, int lease) {
    NSString *parent = [NSString stringWithFormat:@"%d", getpid()];
    char *args[] = {(char *)launcher.fileSystemRepresentation, (char *)monitorFlag.UTF8String,
                    (char *)state.fileSystemRepresentation, (char *)identity.UTF8String, (char *)parent.UTF8String, NULL};
    posix_spawn_file_actions_t files;
    posix_spawnattr_t attrs;
    posix_spawn_file_actions_init(&files);
    posix_spawnattr_init(&attrs);
    // CLOEXEC_DEFAULT excludes other application FDs, including the exclusive control lock.
    posix_spawnattr_setflags(&attrs, POSIX_SPAWN_CLOEXEC_DEFAULT | POSIX_SPAWN_SETPGROUP);
    posix_spawnattr_setpgroup(&attrs, 0);
    posix_spawn_file_actions_addopen(&files, 0, "/dev/null", O_RDONLY, 0);
    posix_spawn_file_actions_addopen(&files, 1, "/dev/null", O_WRONLY, 0);
    posix_spawn_file_actions_addopen(&files, 2, "/dev/null", O_WRONLY, 0);
    if (lease == monitorLease) posix_spawn_file_actions_addinherit_np(&files, lease);
    else posix_spawn_file_actions_adddup2(&files, lease, monitorLease);
    pid_t child;
    int status = posix_spawn(&child, args[0], &files, &attrs, args, *_NSGetEnviron());
    posix_spawnattr_destroy(&attrs);
    posix_spawn_file_actions_destroy(&files);
    if (status) fail(@"无法启动工作台磁盘映像管理进程。");
}

// Before touching the runtime image, gate a normal launch on any unfinished
// update. A GUI started by the live installer is the sole exception.
static void recoverIfNeeded(NSString *launcher, BOOL interactive) {
    NSString *bundle=launcher.stringByDeletingLastPathComponent.stringByDeletingLastPathComponent.stringByDeletingLastPathComponent;
    NSString *root=NSProcessInfo.processInfo.environment[@"MUSIC_WORKBENCH_ROOT"] ?:
        [NSHomeDirectory() stringByAppendingPathComponent:@"Library/Application Support/MusicWorkbenchMac-v0.2"];
    root=root.stringByExpandingTildeInPath;
    char resolved[PATH_MAX];
    if (realpath(bundle.fileSystemRepresentation,resolved))
        bundle=[NSFileManager.defaultManager stringWithFileSystemRepresentation:resolved length:strlen(resolved)];
    NSString *app=recoveryTarget(bundle,root);
    if (!app) return;
    NSString *key=updateKey(app,root);
    NSDictionary *record=readPending([key stringByAppendingString:@".pending"]);
    if (![record[@"app"] isEqual:app]) fail(@"更新记录损坏。请保留应用和备份，暂时不要覆盖安装。");
    int check=updateLock(key);
    if (check<0) {
        if (errno==EWOULDBLOCK && [app isEqual:bundle] &&
            [record[@"token"] isEqual:NSProcessInfo.processInfo.environment[@"MUSIC_WORKBENCH_RESTART_TOKEN"]]) return;
        fail(@"更新正在进行或无法锁定更新记录，请稍后重试。");
    }
    close(check);
    if (!interactive) fail(@"上次更新未完成。请从访达打开工作台并确认恢复。");
    for (NSRunningApplication *other in [NSRunningApplication runningApplicationsWithBundleIdentifier:
                                          @"io.github.dshwithdsh.musicworkbench"]) {
        if (other.processIdentifier!=getpid() && [other.bundleURL.URLByResolvingSymlinksInPath.path isEqual:app])
            fail(@"请先退出正在运行的工作台，再重新打开以恢复更新。");
    }
    [NSApplication sharedApplication];
    NSAlert *alert=[NSAlert new];
    alert.messageText=@"恢复未完成的更新";
    alert.informativeText=@"上次更新意外中断。要核对应用和备份，恢复并打开旧版吗？配置和音乐库会保留。选择取消将退出，稍后可以再试。";
    [alert addButtonWithTitle:@"恢复并打开"];
    [alert addButtonWithTitle:@"取消"];
    if ([alert runModal]!=NSAlertFirstButtonReturn) exit(0);
    NSTask *task=[NSTask new];
    task.executableURL=[NSURL fileURLWithPath:[launcher.stringByDeletingLastPathComponent stringByAppendingPathComponent:@"UpdateHelper"]];
    task.arguments=@[@"--recover",app,root];
    if (![task launchAndReturnError:NULL]) fail(@"无法启动恢复助手，请保留应用和备份。");
    [task waitUntilExit];
    if (task.terminationStatus!=0)
        fail(@"应用或备份无法核对，或文件仍被占用。请保留文件，关闭占用程序后再试。");
    NSString *entry=[app stringByAppendingPathComponent:@"Contents/MacOS/MusicWorkbench"];
    unsetenv("MUSIC_WORKBENCH_RESTART_TOKEN");
    setenv("MUSIC_WORKBENCH_UPDATE_FAILED","1",1);
    execl(entry.fileSystemRepresentation,entry.fileSystemRepresentation,(char *)NULL);
    fail(@"旧版已恢复，请重新打开工作台。");
}


int main(int argc, char **argv) {
    @autoreleasepool {
        @try {
            if (argc == 5 && [monitorFlag isEqual:[NSString stringWithUTF8String:argv[1]]]) {
                return runMonitor([NSString stringWithUTF8String:argv[2]],
                                  [NSString stringWithUTF8String:argv[3]], (pid_t)atoi(argv[4]));
            }
            NSBundle *outer = NSBundle.mainBundle;
            NSString *launcher = outer.executableURL.URLByResolvingSymlinksInPath.path;
            BOOL openWindow = argc == 1 || (argc == 2 && strncmp(argv[1], "-psn_", 5) == 0);
            if (launcher) recoverIfNeeded(launcher,openWindow);
            NSString *image = [[outer.resourceURL URLByAppendingPathComponent:@"WorkbenchRuntime.dmg"] path];
            NSString *uuid = outer.infoDictionary[@"MusicWorkbenchRuntimeID"];
            NSString *cdhash = outer.infoDictionary[@"MusicWorkbenchRuntimeCDHash"];
            NSUUID *buildID = [uuid isKindOfClass:NSString.class] ? [[NSUUID alloc] initWithUUIDString:uuid] : nil;
            NSCharacterSet *nonHex = [[NSCharacterSet characterSetWithCharactersInString:@"0123456789abcdefABCDEF"] invertedSet];
            struct stat payload;
            if (!launcher || !image || !buildID || ![cdhash isKindOfClass:NSString.class] || cdhash.length != 40 ||
                [cdhash rangeOfCharacterFromSet:nonHex].location != NSNotFound ||
                lstat(image.fileSystemRepresentation, &payload) || !S_ISREG(payload.st_mode)) {
                fail(@"工作台缺少完整的运行库，请从安装镜像重新拷贝应用。");
            }
            NSString *root = stateRoot();
            makePrivateDirectory(root);
            NSString *key = [NSString stringWithFormat:@"%@-%llx-%llx", buildID.UUIDString,
                             (unsigned long long)payload.st_dev, (unsigned long long)payload.st_ino];
            NSString *state = [[root stringByAppendingPathComponent:key] stringByResolvingSymlinksInPath];
            makePrivateDirectory(state);
            NSString *mount = [state stringByAppendingPathComponent:@"volume"];
            NSString *receipt = [state stringByAppendingPathComponent:@"receipt"];
            NSString *app = [mount stringByAppendingPathComponent:@"MusicWorkbench.app"];
            int control = lockFile(state, @"control", LOCK_EX);
            int lease = lockFile(state, @"leases", LOCK_SH);
            NSString *identity = mountIdentity(mount);
            BOOL fresh = !identity;
            unsetenv("MUSIC_WORKBENCH_REOPEN_FD");
            BOOL testWindow = argc > 1 && strcmp(argv[1], "--gui-smoke") == 0;
            @try {
                if (fresh) {
                    identity = attachImage(image, mount);
                    if (![identity writeToFile:receipt atomically:YES encoding:NSUTF8StringEncoding error:NULL]) {
                        diskImageCommand(@[@"detach", mount]);
                        fail(@"无法保存工作台运行库的挂载记录。");
                    }
                } else {
                    NSString *record = [NSString stringWithContentsOfFile:receipt encoding:NSUTF8StringEncoding error:NULL];
                    if (![record isEqual:identity]) fail(@"此位置已挂载其他磁盘，工作台未操作该磁盘。");
                }
                verifyRuntime(app, uuid, cdhash);
                if ((openWindow || testWindow) && prepareGUI(state, openWindow)) return 0;
                startMonitor(launcher, state, identity, lease);
            } @catch (NSException *exception) {
                if (fresh) detachOwned(mount, receipt, identity);
                @throw;
            } @finally {
                close(lease);
                close(control);
            }
            NSString *entry = [app stringByAppendingPathComponent:@"Contents/MacOS/MusicWorkbench"];
            setenv("MUSIC_WORKBENCH_LAUNCHER", launcher.fileSystemRepresentation, 1);
            argv[0] = (char *)entry.fileSystemRepresentation;
            execv(argv[0], argv);
            fail(@"无法启动挂载的工作台程序。");
        } @catch (NSException *error) {
            fprintf(stderr, "MusicWorkbench: %s\n", error.reason.UTF8String ?: "Launch failed");
            if (argc == 1 && !isatty(STDERR_FILENO)) {
                [NSApplication sharedApplication];
                NSAlert *alert = [NSAlert new];
                alert.messageText = @"工作台启动失败";
                alert.informativeText = error.reason ?: @"请重新打开安装包。";
                [alert runModal];
            }
            return 1;
        }
    }
    return 1;
}
