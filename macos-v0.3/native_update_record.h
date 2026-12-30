// Shared only by the outer launcher and its installer. The data directory
// holds per-installation state, never a command line or a list of files to run.
#pragma once
#import <Foundation/Foundation.h>
#import <CommonCrypto/CommonDigest.h>
#include <fcntl.h>
#include <sys/file.h>
#include <sys/stat.h>
#include <unistd.h>

static NSString *hexDigest(CC_SHA256_CTX *hash) {
    unsigned char bytes[CC_SHA256_DIGEST_LENGTH];
    CC_SHA256_Final(bytes,hash);
    NSMutableString *hex = [NSMutableString new];
    for (size_t i=0;i<sizeof(bytes);++i) [hex appendFormat:@"%02x",bytes[i]];
    return hex;
}

static NSString *digestData(NSData *data) {
    CC_SHA256_CTX hash;
    CC_SHA256_Init(&hash);
    CC_SHA256_Update(&hash,data.bytes,(CC_LONG)data.length);
    return hexDigest(&hash);
}

static NSString *updateKey(NSString *app, NSString *root) {
    NSData *path = [app.precomposedStringWithCanonicalMapping.lowercaseString dataUsingEncoding:NSUTF8StringEncoding];
    return [root stringByAppendingPathComponent:[@".mwb-update-" stringByAppendingString:digestData(path)]];
}

static BOOL absent(NSString *path) {
    struct stat s;
    return lstat(path.fileSystemRepresentation,&s) && errno==ENOENT;
}

static int updateLock(NSString *key) {
    int fd=open([key stringByAppendingString:@".lock"].fileSystemRepresentation,
                O_RDWR|O_CREAT|O_NOFOLLOW|O_CLOEXEC|O_NONBLOCK,0600);
    struct stat s;
    if (fd<0) return -1;
    if (fstat(fd,&s) || !S_ISREG(s.st_mode) || s.st_nlink!=1 || s.st_uid!=geteuid()) {
        close(fd);
        errno=EPERM;
        return -1;
    }
    if (flock(fd,LOCK_EX|LOCK_NB)) {
        int reason=errno;
        close(fd);
        errno=reason;
        return -1;
    }
    return fd;
}

static BOOL validStageName(NSString *folder) {
    return [folder isKindOfClass:NSString.class] && [folder hasPrefix:@".mwb-update-"] &&
        folder.length>12 && [folder isEqual:folder.lastPathComponent] &&
        [folder lengthOfBytesUsingEncoding:NSUTF8StringEncoding]==strlen(folder.UTF8String);
}

static inline NSData *serializeRecord(NSDictionary *record) {
    return [NSPropertyListSerialization dataWithPropertyList:record format:NSPropertyListBinaryFormat_v1_0
                                                   options:0 error:NULL];
}

static NSDictionary *recordDict(NSData *data) {
    if (![data isKindOfClass:NSData.class]) return nil;
    id value=[NSPropertyListSerialization propertyListWithData:data options:0 format:NULL error:NULL];
    return [value isKindOfClass:NSDictionary.class] ? value : nil;
}

static NSDictionary *readPending(NSString *path) {
    int fd=open(path.fileSystemRepresentation,O_RDONLY|O_NOFOLLOW|O_CLOEXEC|O_NONBLOCK);
    if (fd<0) return nil;
    struct stat s;
    if (fstat(fd,&s) || !S_ISREG(s.st_mode) || s.st_nlink!=1 || s.st_size<1 ||
        s.st_size>32768 || s.st_uid!=geteuid() || (s.st_mode & 0022)) { close(fd); return nil; }
    NSMutableData *data=[NSMutableData dataWithLength:(NSUInteger)s.st_size];
    ssize_t n=read(fd,data.mutableBytes,data.length);
    close(fd);
    if (n!=s.st_size) return nil;
    NSDictionary *envelope=recordDict(data);
    NSData *body=envelope[@"body"];
    if (![body isKindOfClass:NSData.class] || ![digestData(body) isEqual:envelope[@"sha256"]]) return nil;
    NSDictionary *record=recordDict(body);
    NSString *app=record[@"app"], *token=record[@"token"];
    if (![record[@"schema"] isEqual:@1] || ![app isKindOfClass:NSString.class] ||
        !app.isAbsolutePath || ![app.pathExtension isEqual:@"app"] ||
        [app lengthOfBytesUsingEncoding:NSUTF8StringEncoding]!=strlen(app.UTF8String) ||
        [app.pathComponents containsObject:@".."] || [app.pathComponents containsObject:@"."] || !validStageName(record[@"stage"]) ||
        ![record[@"before"] isKindOfClass:NSDictionary.class] ||
        ![record[@"after"] isKindOfClass:NSDictionary.class] ||
        ![token isKindOfClass:NSString.class] || ![[NSUUID alloc] initWithUUIDString:token]) return nil;
    return record;
}


// If a two-step replacement was interrupted between the two moves, the
// original path is absent. Opening the staged app can restore that one
// sibling only. Never select a destination from an arbitrary record.
static inline NSString *recoveryTarget(NSString *bundle, NSString *root) {
    if (!absent([updateKey(bundle,root) stringByAppendingString:@".pending"])) return bundle;
    NSString *stage=bundle.stringByDeletingLastPathComponent;
    if (!validStageName(stage.lastPathComponent) || ![bundle.lastPathComponent isEqual:@"MusicWorkbench.app"]) return nil;
    NSString *target=nil;
    for (NSString *name in [NSFileManager.defaultManager contentsOfDirectoryAtPath:root error:NULL]) {
        if (![name hasPrefix:@".mwb-update-"] || ![name hasSuffix:@".pending"]) continue;
        NSString *path=[root stringByAppendingPathComponent:name];
        NSDictionary *record=readPending(path);
        NSString *app=record[@"app"];
        if (![record[@"stage"] isEqual:stage.lastPathComponent] ||
            ![app.stringByDeletingLastPathComponent isEqual:stage.stringByDeletingLastPathComponent] ||
            ![[updateKey(app,root) stringByAppendingString:@".pending"] isEqual:path]) continue;
        if (target) return bundle; // Multiple matches are unsafe, block startup.
        target=app;
    }
    return target ?: bundle;
}
