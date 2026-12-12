// AppKit's native table view for the two task lists. Included by native_glass.m.
#import "native_task_order.h"
#import "native_task_drag.h"
@class MWTableHost, MWTableScroll;
@interface MWTaskTable : NSTableView
@property (weak) MWTableHost *host;
@end

@interface MWTaskCell : NSTableCellView
@property (strong) NSColor *ink;
@property (strong) NSProgressIndicator *progress;
@property (strong) NSProgressIndicator *spinner;
@property BOOL hasSymbol;
- (CGFloat)naturalTextWidth;
- (CGFloat)drawingWidthInBounds:(NSRect)bounds;
@end

@implementation MWTaskCell
- (instancetype)initWithFrame:(NSRect)frame {
    if (!(self = [super initWithFrame:frame])) return nil;
    NSTextField *field = MWLabel(@"", 13, NSFontWeightRegular, NSColor.labelColor);
    field.usesSingleLineMode = YES;
    NSImageView *icon = [NSImageView new];
    [icon setAccessibilityElement:NO];
    [self addSubview:field];
    [self addSubview:icon];
    self.textField = field;
    self.imageView = icon;
    return self;
}
- (CGFloat)naturalTextWidth {
    // Measure untruncated glyphs, including CJK fallback, with the displayed font.
    NSAttributedString *text = [[NSAttributedString alloc] initWithString:self.textField.stringValue
        attributes:@{NSFontAttributeName:self.textField.font}];
    return ceil(text.size.width);
}
- (CGFloat)drawingWidthInBounds:(NSRect)bounds {
    NSCell *renderer = self.textField.cell;
    return NSWidth([renderer drawingRectForBounds:bounds]);
}
- (void)layout {
    [super layout];
    CGFloat h = NSHeight(self.bounds), w = NSWidth(self.bounds), inset = 5, iconSize = 15, gap = 3;
    CGFloat iconX = inset, left = self.hasSymbol ? inset + iconSize + gap : inset;
    BOOL spin = self.spinner && !self.spinner.hidden;
    if (spin) left += 14 + gap;
    CGFloat textWidth = MAX(0, w - left - inset);
    if (self.hasSymbol && self.textField.alignment == NSTextAlignmentCenter) {
        // A centered, truncating NSTextField can elide the label even at its
        // intrinsic width. Include the renderer's insets and rounding room.
        NSRect probe = NSMakeRect(0, 0, 512, h);
        CGFloat insets = MAX(0, NSWidth(probe) - [self drawingWidthInBounds:probe]);
        CGFloat natural = [self naturalTextWidth];
        textWidth = MIN(textWidth, natural + MIN(24, MAX(16, insets + 8)));
        NSRect fieldBounds = NSMakeRect(0, 0, textWidth, h);
        NSLineBreakMode mode = [self drawingWidthInBounds:fieldBounds] >= natural + 1 ?
            NSLineBreakByClipping : NSLineBreakByTruncatingTail;
        if (self.textField.lineBreakMode != mode) self.textField.lineBreakMode = mode;
        iconX = MAX(inset, floor((w - iconSize - gap - textWidth) / 2));
        left = iconX + iconSize + gap;
    } else if (self.textField.lineBreakMode != NSLineBreakByTruncatingTail) {
        self.textField.lineBreakMode = NSLineBreakByTruncatingTail;
    }
    self.imageView.frame = NSMakeRect(iconX, floor((h - iconSize) / 2), iconSize, iconSize);
    if (spin) self.spinner.frame = NSMakeRect(inset, floor((h - 14) / 2), 14, 14);
    CGFloat th = MIN(h, ceil(self.textField.fittingSize.height));
    BOOL bar = self.progress && !self.progress.hidden;
    // The bar owns the bottom 7 pt and keeps a 2 pt gap below the text, so a
    // 5 pt hairline can no longer hide the progress inside a 29 pt row.
    CGFloat barHeight = 7, barInset = 3, barGap = 2;
    CGFloat textY = floor((h - th) / 2);
    if (bar) {
        CGFloat room = MAX(0, h - barInset - barHeight - barGap);
        textY = barInset + barHeight + barGap + floor((room - th) / 2);
        self.progress.frame = NSMakeRect(inset, self.isFlipped ? h - barInset - barHeight : barInset,
                                         MAX(0, w - 2 * inset), barHeight);
    }
    if (bar && self.isFlipped) textY = h - textY - th;
    self.textField.frame = NSMakeRect(left, textY, textWidth, th);
}
- (void)refreshInk {
    NSColor *color = self.backgroundStyle == NSBackgroundStyleEmphasized ? NSColor.alternateSelectedControlTextColor : self.ink;
    self.textField.textColor = color;
    self.imageView.contentTintColor = color;
}
- (void)setBackgroundStyle:(NSBackgroundStyle)style {
    [super setBackgroundStyle:style];
    [self refreshInk];
}
@end

@interface MWTableHost : NSObject <NSTableViewDataSource, NSTableViewDelegate>
@property (weak) MWChrome *chrome;
@property (strong) MWTaskTable *table;
@property (strong) MWTableScroll *scroll;
@property (strong) NSTextField *emptyLabel;
@property (strong) NSArray<NSDictionary *> *columns;
@property (strong) NSMutableArray<NSString *> *ids;
@property (strong) NSMutableDictionary<NSString *, NSDictionary *> *rows;
@property (strong) NSMutableDictionary<NSString *, NSDictionary *> *savedLayouts;
@property (strong) NSMutableDictionary<NSString *, NSSortDescriptor *> *sortByView;
@property (copy) NSString *viewName;
@property (copy) NSString *focusID;
@property (strong) NSData *snapshotData;
@property BOOL applying;
@property NSRect slot;
@property CGFloat rootWidth, rootHeight;
- (instancetype)initWithChrome:(MWChrome *)chrome;
- (void)contextAtRow:(NSInteger)row event:(NSEvent *)event;
- (void)activateRow:(NSInteger)row;
- (void)applyState:(NSDictionary *)state;
- (void)refreshEmpty;
- (NSRect)rootRect:(NSRect)rect from:(NSView *)view;
- (NSDictionary *)snapshot;
@end

// A real static-text AX element anchored to the viewport, not a fake data
// row. Keep pointer and keyboard events going to the table underneath it.
@interface MWTablePlaceholder : NSTextField
@end
@implementation MWTablePlaceholder
- (NSView *)hitTest:(NSPoint)point { return nil; }
@end
// AppKit tiles the document and header clip views independently. A constraint
// on the initial zero-sized clip view can leave the hint over the header.
@interface MWTableScroll : NSScrollView
@property (weak) NSTextField *placeholder;
@end
@implementation MWTableScroll
- (void)positionPlaceholder {
    NSTextField *label = self.placeholder;
    if (!label) return;
    NSRect body = self.contentView.frame;
    CGFloat height = ceil(label.intrinsicContentSize.height);
    NSRect frame = NSZeroRect;
    if (height > 0 && NSHeight(body) >= height + 8 && NSWidth(body) > 24) {
        frame = NSMakeRect(NSMinX(body) + 12, floor(NSMidY(body) - height / 2),
                           NSWidth(body) - 24, height);
    }
    if (!NSEqualRects(label.frame, frame)) label.frame = frame;
}
- (void)tile {
    [super tile];
    [self positionPlaceholder];
}
- (void)layout {
    [super layout];
    [self positionPlaceholder];
}
@end
static NSTextField *MWEmptyLabel(MWTableScroll *scroll, NSString *message) {
    NSTextField *label = [MWTablePlaceholder labelWithString:message];
    label.textColor = NSColor.secondaryLabelColor;
    label.alignment = NSTextAlignmentCenter;
    label.lineBreakMode = NSLineBreakByTruncatingTail;
    label.toolTip = message;
    scroll.placeholder = label;
    [scroll addSubview:label positioned:NSWindowAbove relativeTo:scroll.contentView];
    [scroll positionPlaceholder];
    return label;
}

@implementation MWTaskTable
- (void)drawBackgroundInClipRect:(NSRect)clipRect {
    [NSColor.controlBackgroundColor setFill];
    NSRectFill(clipRect);
    if (!self.numberOfRows) return;
    // The header is in a separate clip view; it is not in table coordinates.
    NSRect rows = NSUnionRect([self rectOfRow:0], [self rectOfRow:self.numberOfRows - 1]);
    NSRect dirty = NSIntersectionRect(clipRect, rows);
    if (NSIsEmptyRect(dirty)) return;
    [NSGraphicsContext saveGraphicsState];
    NSRectClip(dirty);
    [super drawBackgroundInClipRect:dirty];
    [NSGraphicsContext restoreGraphicsState];
}
- (void)rightMouseDown:(NSEvent *)event {
    [self.host contextAtRow:[self rowAtPoint:[self convertPoint:event.locationInWindow fromView:nil]] event:event];
}
- (void)mouseDown:(NSEvent *)event {
    if (event.modifierFlags & NSEventModifierFlagControl) [self rightMouseDown:event];
    else [super mouseDown:event];
}
- (void)keyDown:(NSEvent *)event {
    if (event.keyCode == 36 || event.keyCode == 76) [self.host activateRow:self.selectedRow];
    else [super keyDown:event];
}
@end

static NSString *MWTableString(id value) {
    return [value isKindOfClass:NSString.class] ? value : @"";
}

static NSColor *MWStatusColor(NSString *state) {
    if ([@[@"success", @"failed", @"active", @"muted", @"cancelled", @"review", @"waiting"] containsObject:state]) {
        return [NSColor colorWithName:nil dynamicProvider:^NSColor *(NSAppearance *appearance) {
            BOOL dark = [[appearance bestMatchFromAppearancesWithNames:@[NSAppearanceNameAqua, NSAppearanceNameDarkAqua]]
                         isEqualToString:NSAppearanceNameDarkAqua];
            if ([state isEqualToString:@"success"]) return MWColor(dark ? 0x8de2a5 : 0x126438);
            if ([state isEqualToString:@"failed"]) return MWColor(dark ? 0xffa5a5 : 0xb02b35);
            if ([state isEqualToString:@"cancelled"]) return MWColor(dark ? 0xcaafff : 0x674198);
            if ([state isEqualToString:@"review"]) return MWColor(dark ? 0xffcc80 : 0x8c5600);
            if ([state isEqualToString:@"muted"] || [state isEqualToString:@"waiting"]) return MWColor(dark ? 0xc5c5ce : 0x565660);
            return MWColor(dark ? 0x8bc7ff : 0x195b9c);
        }];
    }
    return NSColor.labelColor;
}

static NSString *MWStatusIcon(NSString *state) {
    return @{@"success":@"checkmark.circle.fill", @"failed":@"exclamationmark.circle.fill",
             @"cancelled":@"xmark.circle", @"review":@"exclamationmark.triangle", @"waiting":@"clock",
             @"active":@"arrow.down.circle", @"muted":@"arrow.uturn.forward.circle"}[state];
}

static NSDictionary *MWTableJSON(const char *json) {
    if (!json) return nil;
    id data = [NSJSONSerialization JSONObjectWithData:[MWText(json) dataUsingEncoding:NSUTF8StringEncoding]
                                             options:0 error:NULL];
    return [data isKindOfClass:NSDictionary.class] ? data : nil;
}

@implementation MWTableHost
- (instancetype)initWithChrome:(MWChrome *)chrome {
    if (!(self = [super init])) return nil;
    _chrome = chrome;
    _ids = [NSMutableArray array];
    _rows = [NSMutableDictionary dictionary];
    _savedLayouts = [NSMutableDictionary dictionary];
    _sortByView = [NSMutableDictionary dictionary];
    _columns = @[];
    _focusID = @"";
    _viewName = @"";
    _table = [[MWTaskTable alloc] initWithFrame:NSZeroRect];
    _table.host = self;
    _table.delegate = self;
    _table.dataSource = self;
    _table.target = self;
    _table.doubleAction = @selector(doubleClicked:);
    _table.style = NSTableViewStyleFullWidth;
    _table.rowHeight = 29;
    _table.usesAutomaticRowHeights = NO;
    _table.intercellSpacing = NSMakeSize(2, 1);
    _table.usesAlternatingRowBackgroundColors = YES;
    _table.allowsMultipleSelection = YES;
    _table.allowsEmptySelection = YES;
    _table.allowsColumnReordering = NO;
    _table.allowsColumnResizing = YES;
    _table.columnAutoresizingStyle = NSTableViewNoColumnAutoresizing;
    _table.selectionHighlightStyle = NSTableViewSelectionHighlightStyleRegular;
    _table.focusRingType = NSFocusRingTypeExterior;
    // A header click must sort, never select the whole column and turn the
    // selection event into an "everything is selected" multi-edit.
    _table.allowsColumnSelection = NO;
    [_table setDraggingSourceOperationMask:NSDragOperationCopy forLocal:NO];
    [_table setDraggingSourceOperationMask:NSDragOperationNone forLocal:YES];
    _scroll = [[MWTableScroll alloc] initWithFrame:NSZeroRect];
    _scroll.borderType = NSNoBorder;
    _scroll.hasVerticalScroller = YES;
    _scroll.hasHorizontalScroller = YES;
    _scroll.autohidesScrollers = YES;
    _scroll.documentView = _table;
    _emptyLabel = MWEmptyLabel(_scroll, @"");
    _scroll.hidden = YES;
    [chrome.window.contentView addSubview:_scroll positioned:NSWindowAbove relativeTo:nil];
    chrome.taskTableScroll = _scroll;
    return self;
}
- (void)refreshEmpty {
    self.emptyLabel.hidden = self.ids.count != 0;
    if (self.emptyLabel.hidden) return;
    NSString *message = [self.viewName isEqual:@"downloads"] ? @"暂无下载任务，添加 Apple Music 链接后开始下载。" : @"暂无转码或归档结果。";
    self.emptyLabel.stringValue = message;
    self.emptyLabel.toolTip = message;
}
- (NSArray<NSString *> *)selectedIDs {
    NSMutableArray *selected = [NSMutableArray array];
    [self.table.selectedRowIndexes enumerateIndexesUsingBlock:^(NSUInteger row, BOOL *stop) {
        if (row < self.ids.count) [selected addObject:self.ids[row]];
    }];
    return selected;
}
- (NSRect)rootRect:(NSRect)rect from:(NSView *)view {
    NSView *root = self.chrome.window.contentView;
    if (!root || NSIsEmptyRect(rect) || NSIsEmptyRect(root.bounds)) return NSZeroRect;
    NSRect content = [view convertRect:rect toView:root];
    CGFloat x = NSMinX(content) - NSMinX(root.bounds);
    CGFloat y = root.isFlipped ? NSMinY(content) - NSMinY(root.bounds) : NSMaxY(root.bounds) - NSMaxY(content);
    CGFloat sx = self.rootWidth / NSWidth(root.bounds), sy = self.rootHeight / NSHeight(root.bounds);
    return NSMakeRect(x * sx, y * sy, NSWidth(content) * sx, NSHeight(content) * sy);
}
- (void)event:(NSString *)type row:(NSInteger)row event:(NSEvent *)event {
    if (self.applying || self.scroll.isHiddenOrHasHiddenAncestor || !self.chrome.window || self.chrome.window.attachedSheet) return;
    NSRect point = NSZeroRect;
    if (event) {
        NSPoint p = [self.table convertPoint:event.locationInWindow fromView:nil];
        point = NSMakeRect(p.x, p.y, 1, 1);
    } else if (row >= 0 && row < (NSInteger)self.ids.count) {
        NSRect r = NSIntersectionRect([self.table rectOfRow:row], self.table.visibleRect);
        point = NSMakeRect(NSMidX(r), NSMidY(r), 1, 1);
    }
    NSRect rootPoint = [self rootRect:point from:self.table];
    NSDictionary *body = @{@"type":type, @"view":self.viewName, @"id":row >= 0 && row < (NSInteger)self.ids.count ? self.ids[row] : @"",
        @"selected":[self selectedIDs], @"focus":self.focusID, @"root_x":@(lround(rootPoint.origin.x)),
        @"root_y":@(lround(rootPoint.origin.y)), @"modifiers":@(event ? event.modifierFlags : 0)};
    NSData *data = [NSJSONSerialization dataWithJSONObject:body options:0 error:NULL];
    if (data) [self.chrome emit:[@"tableEvent:" stringByAppendingString:[[NSString alloc] initWithData:data encoding:NSUTF8StringEncoding]]];
}
- (void)tableViewSelectionDidChange:(NSNotification *)notice {
    if (self.applying) return;
    NSInteger selected = self.table.selectedRow;
    self.focusID = selected >= 0 && selected < (NSInteger)self.ids.count ? self.ids[selected] : @"";
    [self event:@"selection" row:selected event:NSApp.currentEvent];
}
- (void)contextAtRow:(NSInteger)row event:(NSEvent *)event {
    if (row < 0 || row >= (NSInteger)self.ids.count) return;
    [self.chrome.window makeFirstResponder:self.table];
    if (![self.table isRowSelected:row]) [self.table selectRowIndexes:[NSIndexSet indexSetWithIndex:row] byExtendingSelection:NO];
    self.focusID = self.ids[row];
    [self event:@"context" row:row event:event];
}
- (void)activateRow:(NSInteger)row {
    if (row < 0 || row >= (NSInteger)self.ids.count) return;
    self.focusID = self.ids[row];
    [self event:@"double" row:row event:nil];
}
- (void)doubleClicked:(id)sender { [self activateRow:self.table.clickedRow >= 0 ? self.table.clickedRow : self.table.selectedRow]; }
- (NSInteger)numberOfRowsInTableView:(NSTableView *)table { return self.ids.count; }
- (id<NSPasteboardWriting>)tableView:(NSTableView *)table pasteboardWriterForRow:(NSInteger)row {
    if (self.applying || row < 0 || row >= (NSInteger)self.ids.count) return nil;
    return MWTaskDragFileURL(MWTableString(self.rows[self.ids[row]][@"dragPath"]));
}
- (NSView *)tableView:(NSTableView *)table viewForTableColumn:(NSTableColumn *)column row:(NSInteger)row {
    if (row < 0 || row >= (NSInteger)self.ids.count) return nil;
    NSInteger index = [table.tableColumns indexOfObjectIdenticalTo:column];
    if (index < 0 || index >= (NSInteger)self.columns.count) return nil;
    MWTaskCell *cell = [table makeViewWithIdentifier:column.identifier owner:nil];
    if (!cell) {
        cell = [[MWTaskCell alloc] initWithFrame:NSZeroRect];
        cell.identifier = column.identifier;
    }
    NSDictionary *item = self.rows[self.ids[row]];
    NSArray *values = item[@"values"];
    NSString *text = index < (NSInteger)values.count ? MWTableString(values[index]) : @"";
    if ([column.identifier isEqualToString:@"progress"]) {
        if (!cell.progress) {
            cell.progress = [NSProgressIndicator new];
            cell.progress.style = NSProgressIndicatorStyleBar;
            cell.progress.indeterminate = NO;
            cell.progress.controlSize = NSControlSizeMini;
            cell.progress.minValue = 0;
            cell.progress.maxValue = 100;
            [cell.progress setAccessibilityElement:NO];
            [cell addSubview:cell.progress];
        }
        cell.progress.hidden = ![text hasSuffix:@"%"];
        cell.progress.doubleValue = MIN(100, MAX(0, text.doubleValue));
    }
    NSString *state = MWTableString(item[@"state"]);
    BOOL status = [column.identifier isEqualToString:@"status"];
    NSString *symbol = status ? MWStatusIcon(state) : nil;
    cell.hasSymbol = symbol != nil;
    cell.imageView.hidden = !cell.hasSymbol;
    cell.imageView.image = symbol ? MWSymbol(symbol, 12, NSFontWeightSemibold) : nil;
    cell.ink = status ? MWStatusColor(state) : NSColor.labelColor;
    cell.textField.stringValue = text;
    NSString *align = self.columns[index][@"align"];
    cell.textField.alignment = [align isEqualToString:@"right"] ? NSTextAlignmentRight :
        ([align isEqualToString:@"center"] ? NSTextAlignmentCenter : NSTextAlignmentLeft);
    cell.textField.font = [column.identifier isEqualToString:@"progress"] ?
        [NSFont monospacedDigitSystemFontOfSize:13 weight:NSFontWeightRegular] :
        [NSFont systemFontOfSize:13 weight:status ? NSFontWeightMedium : NSFontWeightRegular];
    [cell.textField setAccessibilityLabel:text];
    cell.toolTip = text;
    cell.needsLayout = YES;
    [cell refreshInk];
    return cell;
}
- (void)rememberLayout {
    if (!self.viewName.length) return;
    NSMutableDictionary *widths = [NSMutableDictionary dictionary];
    for (NSTableColumn *column in self.table.tableColumns) widths[column.identifier] = @(column.width);
    self.savedLayouts[self.viewName] = @{@"widths":widths, @"origin":[NSValue valueWithPoint:self.scroll.contentView.bounds.origin]};
}
- (void)tableViewColumnDidResize:(NSNotification *)notification {
    if (!self.applying && self.table.headerView.resizedColumn >= 0) [self rememberLayout];
}
- (void)fitColumns {
    if (!self.columns.count || NSWidth(self.scroll.bounds) <= 1) return;
    CGFloat available = NSWidth(self.scroll.contentView.bounds) - self.table.intercellSpacing.width * self.columns.count;
    if (available < 1) return;
    CGFloat desired = 0, minimum = 0, grow = 0;
    NSDictionary *preferences = self.savedLayouts[self.viewName][@"widths"];
    NSMutableArray *preferred = [NSMutableArray array];
    for (NSUInteger i = 0; i < self.columns.count; ++i) {
        NSTableColumn *column = self.table.tableColumns[i];
        CGFloat w = MAX(column.minWidth, [(preferences[column.identifier] ?: self.columns[i][@"width"]) doubleValue]);
        desired += w;
        minimum += column.minWidth;
        if ([self.columns[i][@"stretch"] boolValue]) grow += w;
        [preferred addObject:@(w)];
    }
    for (NSUInteger i = 0; i < self.columns.count; ++i) {
        NSTableColumn *column = self.table.tableColumns[i];
        CGFloat w = [preferred[i] doubleValue];
        if (desired > available && desired > minimum)
            w = column.minWidth + (w - column.minWidth) * MAX(0, available - minimum) / (desired - minimum);
        else if (grow > 0 && [self.columns[i][@"stretch"] boolValue])
            w += MAX(0, available - desired) * w / grow;
        column.width = MAX(column.minWidth, floor(w));
    }
}
- (void)refreshSortIndicator {
    NSSortDescriptor *sort = self.sortByView[self.viewName];
    for (NSTableColumn *column in self.table.tableColumns) {
        NSImage *indicator = [sort.key isEqualToString:column.identifier] ?
            [NSImage imageWithSystemSymbolName:(sort.ascending ? @"chevron.up" : @"chevron.down")
                       accessibilityDescription:(sort.ascending ? @"升序" : @"降序")] : nil;
        [self.table setIndicatorImage:indicator inTableColumn:column];
    }
}
- (void)tableView:(NSTableView *)table didClickTableColumn:(NSTableColumn *)column {
    if (self.applying || !self.viewName.length) return;
    NSSortDescriptor *previous = self.sortByView[self.viewName];
    BOOL ascending = ![previous.key isEqualToString:column.identifier] || !previous.ascending;
    self.sortByView[self.viewName] = [NSSortDescriptor sortDescriptorWithKey:column.identifier ascending:ascending];
    [self applyState:@{@"view":self.viewName, @"sortChanged":@YES}];
}
- (void)setUpColumns:(NSArray *)specs {
    for (NSTableColumn *column in self.table.tableColumns.copy) [self.table removeTableColumn:column];
    self.columns = specs;
    for (NSDictionary *spec in specs) {
        NSTableColumn *column = [[NSTableColumn alloc] initWithIdentifier:spec[@"id"]];
        column.title = MWTableString(spec[@"title"]);
        column.minWidth = MAX(34, [spec[@"minwidth"] doubleValue]);
        column.width = MAX(column.minWidth, [spec[@"width"] doubleValue]);
        column.resizingMask = NSTableColumnUserResizingMask;
        [self.table addTableColumn:column];
    }
    [self fitColumns];
}
- (void)applyState:(NSDictionary *)state {
    NSString *next = MWTableString(state[@"view"]);
    if (![next isEqualToString:@"downloads"] && ![next isEqualToString:@"results"]) return;
    BOOL switched = ![self.viewName isEqualToString:next];
    self.applying = YES;
    @try {
        NSArray *oldIDs = self.ids.copy;
        NSArray *oldSelected = [self selectedIDs];
        NSRect viewport = self.scroll.contentView.bounds;
        NSInteger first = [self.table rowAtPoint:NSMakePoint(NSMinX(viewport) + 1, NSMinY(viewport) + 1)];
        NSString *topID = first >= 0 && first < (NSInteger)oldIDs.count ? oldIDs[first] : nil;
        CGFloat intraRow = topID ? NSMinY(viewport) - NSMinY([self.table rectOfRow:first]) : 0;
        if (switched) {
            [self rememberLayout];
            self.viewName = next;
            self.focusID = @"";
            [self.table setAccessibilityLabel:[next isEqualToString:@"downloads"] ? @"下载队列" : @"转码与成品"];
        }
        NSArray *specs = state[@"columns"];
        BOOL columnsChanged = specs && (switched || ![specs isEqual:self.columns]);
        if (columnsChanged) [self setUpColumns:specs];
        NSArray *all = state[@"rows"];
        NSMutableDictionary *records = all || switched ? [NSMutableDictionary dictionary] : self.rows;
        NSMutableArray *ids = all || switched ? [NSMutableArray array] : self.ids;
        NSMutableSet *changed = [NSMutableSet set];
        for (NSString *key in state[@"removed"]) {
            if (records[key]) { [records removeObjectForKey:key]; [ids removeObject:key]; }
        }
        for (NSDictionary *item in (all ?: state[@"updates"])) {
            NSString *key = MWTableString(item[@"id"]);
            if (!key.length) continue;
            if (!records[key]) [ids addObject:key];
            NSDictionary *value = item;
            if (!all && records[key]) {
                NSMutableDictionary *updated = [records[key] mutableCopy];
                [updated addEntriesFromDictionary:item];
                value = updated;
            }
            if (![self.rows[key] isEqual:value]) [changed addObject:key];
            records[key] = value;
        }
        NSSortDescriptor *sort = self.sortByView[next];
        BOOL sortChanged = [state[@"sortChanged"] boolValue];
        if (sort && (sortChanged || all || switched || columnsChanged || state[@"updates"] || state[@"removed"])) {
            NSUInteger column = [self.columns indexOfObjectPassingTest:^BOOL(NSDictionary *spec, NSUInteger idx, BOOL *stop) {
                return [spec[@"id"] isEqual:sort.key];
            }];
            if (column != NSNotFound) {
                MWOrderTaskIDs(ids, records, column, sort.ascending);
            }
        }
        if (sortChanged || switched || columnsChanged) [self refreshSortIndicator];
        self.ids = ids;
        self.rows = records;
        BOOL structureChanged = ![ids isEqual:oldIDs];
        BOOL reloadedAll = switched || columnsChanged;
        if (reloadedAll) {
            [self.table reloadData];
        } else if (structureChanged) {
            NSSet *before = [NSSet setWithArray:oldIDs];
            NSSet *after = [NSSet setWithArray:ids];
            NSMutableIndexSet *removed = [NSMutableIndexSet indexSet], *inserted = [NSMutableIndexSet indexSet];
            NSMutableArray *oldKept = [NSMutableArray array], *newKept = [NSMutableArray array];
            [oldIDs enumerateObjectsUsingBlock:^(NSString *key, NSUInteger idx, BOOL *stop) {
                if ([after containsObject:key]) [oldKept addObject:key]; else [removed addIndex:idx];
            }];
            [ids enumerateObjectsUsingBlock:^(NSString *key, NSUInteger idx, BOOL *stop) {
                if ([before containsObject:key]) [newKept addObject:key]; else [inserted addIndex:idx];
            }];
            if ([oldKept isEqual:newKept]) {
                [self.table beginUpdates];
                if (removed.count) [self.table removeRowsAtIndexes:removed withAnimation:NSTableViewAnimationEffectNone];
                if (inserted.count) [self.table insertRowsAtIndexes:inserted withAnimation:NSTableViewAnimationEffectNone];
                [self.table endUpdates];
            } else {
                [self.table reloadData];
                reloadedAll = YES;
            }
        }
        // A full reload already reads the updated rows; only patch cells after incremental updates.
        if (!reloadedAll && changed.count && self.columns.count) {
            NSIndexSet *indexes = [ids indexesOfObjectsPassingTest:^BOOL(NSString *key, NSUInteger idx, BOOL *stop) {
                return [changed containsObject:key];
            }];
            [self.table reloadDataForRowIndexes:indexes columnIndexes:[NSIndexSet indexSetWithIndexesInRange:NSMakeRange(0, self.columns.count)]];
        }
        [self refreshEmpty];
        if (state[@"selected"] || structureChanged || switched || columnsChanged) {
            NSSet *selected = [NSSet setWithArray:state[@"selected"] ?: (switched ? @[] : oldSelected)];
            NSIndexSet *indexes = [ids indexesOfObjectsPassingTest:^BOOL(NSString *key, NSUInteger idx, BOOL *stop) {
                return [selected containsObject:key];
            }];
            if (![indexes isEqual:self.table.selectedRowIndexes]) [self.table selectRowIndexes:indexes byExtendingSelection:NO];
        }
        if (state[@"focus"]) self.focusID = MWTableString(state[@"focus"]);
        if (!records[self.focusID]) self.focusID = @"";
        if (switched) {
            NSValue *saved = self.savedLayouts[next][@"origin"];
            [self.scroll.contentView scrollToPoint:(saved ? saved.pointValue : NSZeroPoint)];
            [self.scroll reflectScrolledClipView:self.scroll.contentView];
        } else if (structureChanged && topID && records[topID]) {
            NSInteger index = [ids indexOfObject:topID];
            [self.scroll.contentView scrollToPoint:NSMakePoint(viewport.origin.x, NSMinY([self.table rectOfRow:index]) + intraRow)];
            [self.scroll reflectScrolledClipView:self.scroll.contentView];
        }
        NSString *see = MWTableString(state[@"see"]);
        if (see.length && records[see]) [self.table scrollRowToVisible:[ids indexOfObject:see]];
    } @finally { self.applying = NO; }
}
- (NSDictionary *)snapshot {
    [self.scroll layoutSubtreeIfNeeded];
    [self.table layoutSubtreeIfNeeded];
    NSRect visible = self.table.visibleRect;
    BOOL shown = !self.scroll.isHiddenOrHasHiddenAncestor && self.scroll.window != nil;
    NSMutableArray *cols = [NSMutableArray array], *rows = [NSMutableArray array];
    __block NSDictionary *result;
    [self.table.effectiveAppearance performAsCurrentDrawingAppearance:^{
        for (NSUInteger i = 0; i < self.table.tableColumns.count; ++i) {
            NSTableColumn *column = self.table.tableColumns[i];
            NSRect header = [self.table.headerView headerRectOfColumn:i];
            [cols addObject:@{@"id":column.identifier, @"title":column.title, @"width":@(column.width),
                @"frame":MWRect([self rootRect:header from:self.table.headerView])}];
        }
        for (NSUInteger i = 0; i < self.ids.count; ++i) {
            NSString *key = self.ids[i];
            NSDictionary *item = self.rows[key];
            NSMutableArray *cells = [NSMutableArray array], *frames = [NSMutableArray array];
            NSArray *foreground = MWRGB(NSColor.labelColor);
            NSRect row = NSIntersectionRect([self.table rectOfRow:i], visible);
            for (NSUInteger j = 0; j < cols.count; ++j) {
                NSRect frame = shown ? NSIntersectionRect([self.table frameOfCellAtColumn:j row:i], visible) : NSZeroRect;
                MWTaskCell *cell = NSIsEmptyRect(frame) ? nil : (MWTaskCell *)[self.table viewAtColumn:j row:i makeIfNecessary:YES];
                [cell layoutSubtreeIfNeeded];
                NSRect textFrame = cell ? [cell.textField convertRect:cell.textField.bounds toView:self.table] : NSZeroRect;
                CGFloat natural = [cell naturalTextWidth], drawable = [cell drawingWidthInBounds:cell.textField.bounds];
                NSRect iconFrame = cell.hasSymbol ? [cell.imageView convertRect:cell.imageView.bounds toView:self.table] : NSZeroRect;
                NSArray *ink = MWRGB(cell.textField.textColor ?: NSColor.labelColor);
                NSArray *rect = MWRect([self rootRect:frame from:self.table]);
                [frames addObject:rect];
                [cells addObject:@{@"id":cols[j][@"id"], @"text":cell.textField.stringValue ?: @"",
                                   @"frame":rect, @"text_frame":MWRect([self rootRect:NSIntersectionRect(textFrame, frame) from:self.table]),
                                   @"icon_frame":MWRect([self rootRect:NSIntersectionRect(iconFrame, frame) from:self.table]),
                                   @"natural_text_width":@(natural), @"text_drawing_width":@(drawable),
                                   @"text_fits":@(cell && drawable >= natural + 1),
                                   @"foreground":ink, @"visible":@(cell != nil), @"symbol_visible":@(cell.hasSymbol && cell.imageView.image != nil),
                                   @"progress":cell.progress && !cell.progress.hidden ? @(cell.progress.doubleValue) : NSNull.null}];
                if ([cols[j][@"id"] isEqualToString:@"status"]) foreground = ink;
            }
            [rows addObject:@{@"id":key, @"values":item[@"values"] ?: @[], @"state":item[@"state"] ?: @"normal",
                             @"visible":@(shown && !NSIsEmptyRect(row)), @"frame":MWRect([self rootRect:row from:self.table]),
                             @"foreground":foreground, @"cells":cells, @"cell_frames":frames}];
        }
        NSView *root = self.chrome.window.contentView;
        NSRect clip = self.scroll.contentView.bounds;
        NSPoint p = [self.scroll.contentView convertPoint:NSMakePoint(NSMidX(clip), NSMidY(clip)) toView:root.superview];
        NSView *hit = [root hitTest:p];
        result = @{@"class":([self.table isKindOfClass:NSTableView.class] ? @"NSTableView" : @""),
                   @"implementation_class":NSStringFromClass(self.table.class), @"scroll_class":([self.scroll isKindOfClass:NSScrollView.class] ? @"NSScrollView" : @""),
                   @"scroll_implementation":NSStringFromClass(self.scroll.class),
                   @"view":self.viewName, @"empty_text":self.emptyLabel.hidden ? @"" : self.emptyLabel.stringValue, @"visible":@(shown), @"frame":MWRect(self.slot),
                   @"hit_test":@(shown && hit && (hit == self.table || [hit isDescendantOf:self.table] || hit == self.scroll.contentView)),
                   @"columns":cols, @"rows":rows, @"selected":[self selectedIDs], @"focus":self.focusID,
                   @"row_height":@(self.table.rowHeight), @"double_action":@(self.table.doubleAction != NULL),
                   @"vertical_scroller":@(self.scroll.hasVerticalScroller), @"horizontal_scroller":@(self.scroll.hasHorizontalScroller),
                   @"multiple_selection":@(self.table.allowsMultipleSelection), @"column_resizing":@(self.table.allowsColumnResizing),
                   @"column_reordering":@(self.table.allowsColumnReordering), @"accessibility_label":self.table.accessibilityLabel ?: @""};
    }];
    return result;
}
@end

void *mw_table_attach(void *handle) {
    if (!handle || !NSThread.isMainThread) return NULL;
    MWChrome *chrome = (__bridge MWChrome *)handle;
    if (!chrome.window.contentView || chrome.taskTableScroll) return NULL;
    return (__bridge_retained void *)[[MWTableHost alloc] initWithChrome:chrome];
}

void mw_table_layout(void *handle, double x, double y, double w, double h, double rootW, double rootH) {
    MWTableHost *host = (__bridge MWTableHost *)handle;
    if (!host || !NSThread.isMainThread || !host.chrome.window) return;
    BOOL shown = w > 0 && h > 0 && rootW > 0 && rootH > 0 && [host.chrome.selected isEqualToString:@"queue"];
    host.scroll.hidden = !shown;
    if (!shown) {
        host.slot = NSZeroRect;
        if (host.chrome.window.firstResponder == host.table) [host.chrome.window makeFirstResponder:host.chrome.window.contentView];
        return;
    }
    host.slot = NSMakeRect(x, y, w, h);
    host.rootWidth = rootW;
    host.rootHeight = rootH;
    NSRect frame = MWParentFrame(host.chrome.window.contentView, host.slot, rootW, rootH);
    BOOL resized = !NSEqualSizes(frame.size, host.scroll.frame.size);
    host.scroll.frame = frame;
    if (resized) {
        [host.scroll tile];
        [host fitColumns];
    }
}

void mw_table_state(void *handle, const char *json) {
    MWTableHost *host = (__bridge MWTableHost *)handle;
    if (!host || !NSThread.isMainThread) return;
    @autoreleasepool {
        NSDictionary *state = MWTableJSON(json);
        if (state) [host applyState:state];
    }
}

const char *mw_table_snapshot(void *handle) {
    MWTableHost *host = (__bridge MWTableHost *)handle;
    if (!host || !NSThread.isMainThread || !host.chrome.window) return "{}";
    @autoreleasepool {
        NSMutableData *data = [[NSJSONSerialization dataWithJSONObject:[host snapshot] options:0 error:NULL] mutableCopy];
        if (!data) return "{}";
        [data appendBytes:"" length:1];
        host.snapshotData = data;
        return host.snapshotData.bytes;
    }
}

int mw_table_press(void *handle, const char *json) {
    MWTableHost *host = (__bridge MWTableHost *)handle;
    if (!host || !NSThread.isMainThread || !host.chrome.window || host.chrome.window.attachedSheet ||
        host.scroll.isHiddenOrHasHiddenAncestor) return 0;
    @autoreleasepool {
        NSDictionary *action = MWTableJSON(json);
        NSString *type = MWTableString(action[@"type"]);
        if ([type isEqualToString:@"key"]) {
            NSString *key = MWTableString(action[@"key"]);
            NSDictionary *chars = @{@"down":@(NSDownArrowFunctionKey), @"up":@(NSUpArrowFunctionKey),
                                    @"home":@(NSHomeFunctionKey), @"end":@(NSEndFunctionKey), @"return":@13};
            NSDictionary *codes = @{@"down":@125, @"up":@126, @"home":@115, @"end":@119, @"return":@36};
            if (!chars[key]) return 0;
            unichar ch = [chars[key] unsignedShortValue];
            NSString *characters = [NSString stringWithCharacters:&ch length:1];
            [host.chrome.window makeFirstResponder:host.table];
            NSEvent *event = [NSEvent keyEventWithType:NSEventTypeKeyDown location:NSZeroPoint
                modifierFlags:[action[@"extend"] boolValue] ? NSEventModifierFlagShift : 0 timestamp:NSProcessInfo.processInfo.systemUptime
                windowNumber:host.chrome.window.windowNumber context:nil characters:characters
                charactersIgnoringModifiers:characters isARepeat:NO keyCode:[codes[key] unsignedShortValue]];
            [host.table keyDown:event];
            return 1;
        }
        if ([type isEqualToString:@"sortHeader"]) {
            NSTableColumn *column = [host.table tableColumnWithIdentifier:MWTableString(action[@"column"])];
            if (!column) return 0;
            [host tableView:host.table didClickTableColumn:column];
            return 1;
        }
        NSUInteger row = [host.ids indexOfObject:MWTableString(action[@"id"])];
        if (row == NSNotFound) return 0;
        if ([type isEqualToString:@"selection"]) {
            [host.chrome.window makeFirstResponder:host.table];
            [host.table selectRowIndexes:[NSIndexSet indexSetWithIndex:row] byExtendingSelection:[action[@"extend"] boolValue]];
        } else if ([type isEqualToString:@"context"]) {
            [host contextAtRow:row event:nil];
        } else if ([type isEqualToString:@"double"]) {
            [host.table selectRowIndexes:[NSIndexSet indexSetWithIndex:row] byExtendingSelection:NO];
            [host.table sendAction:host.table.doubleAction to:host.table.target];
        } else return 0;
        return 1;
    }
}

void mw_table_detach(void *handle) {
    if (!handle || !NSThread.isMainThread) return;
    MWTableHost *host = CFBridgingRelease(handle);
    if (host.chrome.window.firstResponder == host.table) [host.chrome.window makeFirstResponder:host.chrome.window.contentView];
    host.table.delegate = nil;
    host.table.dataSource = nil;
    host.table.target = nil;
    host.table.host = nil;
    [host.scroll removeFromSuperview];
    host.chrome.taskTableScroll = nil;
}



