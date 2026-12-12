#pragma once
#import <Foundation/Foundation.h>

static inline NSURL *MWTaskDragFileURL(NSString *path) {
    if (!path.isAbsolutePath) return nil;
    NSURL *url = [NSURL fileURLWithPath:path];
    NSNumber *regular = nil, *link = nil;
    if (![url getResourceValue:&regular forKey:NSURLIsRegularFileKey error:NULL] || !regular.boolValue ||
        ![url getResourceValue:&link forKey:NSURLIsSymbolicLinkKey error:NULL] || link.boolValue) return nil;
    return url;
}
