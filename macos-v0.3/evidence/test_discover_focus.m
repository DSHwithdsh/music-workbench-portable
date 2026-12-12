// Exercise production event encoding using Foundation doubles, without NSApplication.
#import "../native_glass.m"
#include <assert.h>

@interface FocusFixture : NSObject
@property NSInteger selectedRow, clickedRow;
@property (copy) NSIndexSet *selectedRowIndexes;
@property (strong) id representedObject;
@property (copy) NSDictionary *event;
@property (strong) id menu;
@property (weak) id target;
@property (copy) NSArray *itemArray;
@property (getter=isHidden) BOOL hidden;
@end
@implementation FocusFixture
- (id)window { return nil; }
- (id)copyWithZone:(NSZone *)zone {
    FocusFixture *copy = [FocusFixture new];
    copy.representedObject = self.representedObject;
    if (self.itemArray) copy.itemArray = [[NSArray alloc] initWithArray:self.itemArray copyItems:YES];
    return copy;
}
- (void)emit:(NSString *)text {
    assert([text hasPrefix:@"discoverEvent:"]);
    NSData *json = [[text substringFromIndex:@"discoverEvent:".length] dataUsingEncoding:NSUTF8StringEncoding];
    self.event = [NSJSONSerialization JSONObjectWithData:json options:0 error:NULL];
}
@end

int main(void) {
    @autoreleasepool {
        MWDiscovery *d = [MWDiscovery new];
        FocusFixture *f = [FocusFixture new];
        d.chrome = (id)f; d.table = (id)f;
        d.rows = @[@{@"id":@"a"}, @{@"id":@"b"}];
        f.selectedRowIndexes = [NSIndexSet indexSetWithIndexesInRange:NSMakeRange(0,2)];
        f.selectedRow = 0; f.clickedRow = 1;
        [d expand:nil];
        assert([f.event[@"focus"] isEqual:@"b"] && [f.event[@"type"] isEqual:@"expand"]);
        NSArray *ids = @[@"a",@"b"];
        assert([f.event[@"ids"] isEqual:ids]);
        FocusFixture *original = [FocusFixture new], *view = [FocusFixture new];
        view.representedObject = @"viewSelected";
        original.itemArray = @[view]; f.menu = original; d.page = (id)f;
        NSMenuItem *action = [d catalogMenuForRow:1].itemArray.firstObject;
        assert(action.target == d && [view.representedObject isEqual:@"viewSelected"]);
        assert([action.representedObject[@"ids"] isEqual:ids]);
        assert(![d catalogMenuForRow:-1] && ![d catalogMenuForRow:2]);
        f.event = nil; f.hidden = YES;
        [d menuAction:action];
        assert(!f.event);
        f.hidden = NO;
        [d menuAction:action];
        assert([f.event[@"focus"] isEqual:@"b"] && [f.event[@"type"] isEqual:@"viewSelected"]);
        f.event = nil;
        f.selectedRowIndexes = [NSIndexSet indexSetWithIndex:0];
        assert(![d catalogMenuForRow:1]);
        [d menuAction:action];
        assert(!f.event);
        [d expand:nil];
        assert(!f.event);
        f.representedObject = @"copy";
        [d menuAction:(id)f];
        assert([f.event[@"focus"] isEqual:@"a"] && [f.event[@"type"] isEqual:@"copy"]);
        assert(NSApp == nil);
        puts("Discovery focus: 11 assertions passed without NSApplication");
    }
    return 0;
}
