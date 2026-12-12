// Foundation-only regression: no application, pasteboard or mouse access.
#import "../native_task_drag.h"
#include <assert.h>

int main(int argc, const char **argv) {
    @autoreleasepool {
        assert(argc == 2);
        NSString *root = [NSString stringWithUTF8String:argv[1]];
        NSString *file = [root stringByAppendingPathComponent:@"合成 成品.flac"];
        NSString *link = [root stringByAppendingPathComponent:@"alias.flac"];
        NSFileManager *manager = NSFileManager.defaultManager;
        assert([manager createFileAtPath:file contents:[NSData data] attributes:nil]);
        assert([manager createSymbolicLinkAtPath:link withDestinationPath:file error:NULL]);
        NSURL *url = MWTaskDragFileURL(file);
        assert(url.isFileURL && [url.path isEqualToString:file]);
        assert(!MWTaskDragFileURL(@"relative.flac"));
        assert(!MWTaskDragFileURL(@""));
        assert(!MWTaskDragFileURL(root));
        assert(!MWTaskDragFileURL(link));
        assert(!MWTaskDragFileURL([root stringByAppendingPathComponent:@"missing.flac"]));
    }
    return 0;
}
