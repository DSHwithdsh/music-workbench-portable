#pragma once
#import <Foundation/Foundation.h>

// Sort presentation IDs only; the model and action IDs remain unchanged.
static inline void MWOrderTaskIDs(NSMutableArray<NSString *> *ids, NSDictionary *records,
                                  NSUInteger column, BOOL ascending) {
    [ids sortUsingComparator:^NSComparisonResult(NSString *a, NSString *b) {
        NSArray *left = records[a][@"values"], *right = records[b][@"values"];
        NSString *x = column < left.count && [left[column] isKindOfClass:NSString.class] ? left[column] : @"";
        NSString *y = column < right.count && [right[column] isKindOfClass:NSString.class] ? right[column] : @"";
        NSComparisonResult order = ascending ? [x localizedStandardCompare:y] : [y localizedStandardCompare:x];
        // Break ties the same way across updates and sort directions.
        return order == NSOrderedSame ? [a compare:b options:NSLiteralSearch] : order;
    }];
}
