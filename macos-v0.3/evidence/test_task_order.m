// Headless regression for the same comparator used by the native task table.
#import "../native_task_order.h"

static void Expect(NSArray *actual, NSArray *expected) {
    if (![actual isEqualToArray:expected]) {
        NSLog(@"Expected %@, got %@", expected, actual);
        exit(1);
    }
}

int main(void) {
    @autoreleasepool {
        NSMutableDictionary *records = [@{
            @"b":@{@"values":@[@"2%"]}, @"a":@{@"values":@[@"2%"]},
            @"z":@{@"values":@[@"100%"]}, @"m":@{@"values":@[@"12%"]},
            @"n":@{@"values":@[]}
        } mutableCopy];
        NSMutableArray *ids = [@[@"z", @"b", @"m", @"a", @"n"] mutableCopy];
        MWOrderTaskIDs(ids, records, 0, YES);
        Expect(ids, (@[@"n", @"a", @"b", @"m", @"z"]));
        MWOrderTaskIDs(ids, records, 0, NO);
        Expect(ids, (@[@"z", @"m", @"a", @"b", @"n"]));
        records[@"b"] = @{@"values":@[@"95%"]};
        MWOrderTaskIDs(ids, records, 0, NO);
        Expect(ids, (@[@"z", @"b", @"m", @"a", @"n"]));
        MWOrderTaskIDs(ids, records, 5, YES);
        Expect(ids, (@[@"a", @"b", @"m", @"n", @"z"]));
    }
    return 0;
}
