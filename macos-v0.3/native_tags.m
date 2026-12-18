// AppKit tag editor and its asynchronous selection sheets. Included by native_glass.m.
@class MWTagSurface;
@interface MWTagTable : NSTableView <NSTableViewDataSource, NSTableViewDelegate>
@property (weak) MWTagSurface *surface;
@property (strong) NSTextField *emptyLabel;
@property (copy) NSArray<NSDictionary *> *entries;
@property (copy) NSArray<NSArray *> *menuItems;
- (NSArray *)selectedIDs;
- (void)selectIDs:(NSArray *)ids;
@end

// Finder advertises one file URL per pasteboard item. Register the two
// page scroll views, so hidden pages, text drags and sheets never import.
@interface MWImportScroll : NSScrollView <NSDraggingDestination>
@property (weak) MWChrome *chrome;
@property (copy) NSString *importPage;
- (void)allowFileURLs:(NSString *)page;
- (BOOL)importFiles:(NSPasteboard *)board;
@end

@implementation MWImportScroll
- (void)allowFileURLs:(NSString *)page {
    self.importPage = page;
    [self registerForDraggedTypes:@[NSPasteboardTypeFileURL]];
}
- (BOOL)acceptsFiles {
    return self.window && !self.window.attachedSheet && !self.hiddenOrHasHiddenAncestor &&
           [self.importPage isEqual:self.chrome.selected];
}
- (NSDragOperation)draggingEntered:(id<NSDraggingInfo>)sender {
    if (![self acceptsFiles] || !(sender.draggingSourceOperationMask & NSDragOperationCopy))
        return NSDragOperationNone;
    return [sender.draggingPasteboard availableTypeFromArray:@[NSPasteboardTypeFileURL]]
        ? NSDragOperationCopy : NSDragOperationNone;
}
- (NSDragOperation)draggingUpdated:(id<NSDraggingInfo>)sender { return [self draggingEntered:sender]; }
- (BOOL)prepareForDragOperation:(id<NSDraggingInfo>)sender { return [self draggingEntered:sender] != NSDragOperationNone; }
- (BOOL)performDragOperation:(id<NSDraggingInfo>)sender { return [self importFiles:sender.draggingPasteboard]; }
- (BOOL)importFiles:(NSPasteboard *)board {
    if (![self acceptsFiles]) return NO;
    NSArray *urls = [board readObjectsForClasses:@[NSURL.class]
                                         options:@{NSPasteboardURLReadingFileURLsOnlyKey:@YES}];
    if (!urls.count || urls.count != board.pasteboardItems.count) return NO;
    NSMutableArray *paths = [NSMutableArray new];
    for (NSURL *url in urls) {
        if (!url.isFileURL || !url.path.isAbsolutePath) return NO;
        [paths addObject:url.path];
    }
    NSData *data = [NSJSONSerialization dataWithJSONObject:@{@"page":self.importPage, @"paths":paths}
                                                   options:0 error:NULL];
    if (!data) return NO;
    [self.chrome emit:[@"dropEvent:" stringByAppendingString:
        [[NSString alloc] initWithData:data encoding:NSUTF8StringEncoding]]];
    return YES;
}
@end

@interface MWTagSurface : NSObject <NSTextFieldDelegate, NSTextViewDelegate, NSComboBoxDelegate>
@property (weak) MWChrome *chrome;
@property (strong) MWImportScroll *outer;
@property (strong) MWFlipped *document;
@property (strong) NSMutableDictionary<NSString *, NSView *> *controls;
@property (copy) NSArray<NSDictionary *> *rows;
@property (copy) NSArray<NSArray<NSView *> *> *views;
@property (strong) NSMutableDictionary<NSString *, id> *values;
@property NSInteger tab, serial;
@property BOOL applying;
- (instancetype)initWithChrome:(MWChrome *)chrome rows:(NSArray *)rows serial:(NSInteger)serial;
- (void)emit:(NSString *)type key:(NSString *)key value:(id)value focus:(NSString *)focus;
- (void)relayout;
- (void)apply:(NSDictionary *)payload;
- (NSDictionary *)snapshot;
- (BOOL)press:(NSDictionary *)event;
@end

@implementation MWTagTable
- (NSInteger)numberOfRowsInTableView:(NSTableView *)tableView { return self.entries.count; }
- (NSView *)tableView:(NSTableView *)table viewForTableColumn:(NSTableColumn *)column row:(NSInteger)i {
    if (i < 0 || i >= (NSInteger)self.entries.count) return nil;
    NSTableCellView *cell = [table makeViewWithIdentifier:column.identifier owner:nil];
    if (!cell) {
        cell = [NSTableCellView new];
        cell.identifier = column.identifier;
        NSTextField *text = [NSTextField labelWithString:@""];
        text.lineBreakMode = NSLineBreakByTruncatingTail;
        text.translatesAutoresizingMaskIntoConstraints = NO;
        [cell addSubview:text];
        [NSLayoutConstraint activateConstraints:@[[text.leadingAnchor constraintEqualToAnchor:cell.leadingAnchor constant:3],
            [text.trailingAnchor constraintEqualToAnchor:cell.trailingAnchor constant:-3],
            [text.centerYAnchor constraintEqualToAnchor:cell.centerYAnchor]]];
        cell.textField = text;
    }
    NSArray *vals = self.entries[i][@"values"];
    NSInteger index = column.identifier.integerValue;
    cell.textField.stringValue = index < (NSInteger)vals.count ? [vals[index] description] : @"";
    NSString *role = self.entries[i][@"color"];
    cell.textField.textColor = [role isEqual:@"error"] ? NSColor.systemRedColor :
        [role isEqual:@"success"] ? NSColor.systemGreenColor : [role isEqual:@"warning"] ? NSColor.systemOrangeColor : NSColor.labelColor;
    cell.toolTip = cell.textField.stringValue;
    return cell;
}
- (NSArray *)selectedIDs {
    NSMutableArray *result = [NSMutableArray new];
    [self.selectedRowIndexes enumerateIndexesUsingBlock:^(NSUInteger i, BOOL *stop) {
        if (i < self.entries.count) [result addObject:self.entries[i][@"id"]];
    }];
    return result;
}
- (void)selectIDs:(NSArray *)ids {
    NSSet *wanted = [NSSet setWithArray:ids];
    NSIndexSet *indexes = [self.entries indexesOfObjectsPassingTest:^BOOL(NSDictionary *r, NSUInteger i, BOOL *stop) {
        return [wanted containsObject:r[@"id"]];
    }];
    if (![indexes isEqual:self.selectedRowIndexes]) [self selectRowIndexes:indexes byExtendingSelection:NO];
}
- (void)tableViewSelectionDidChange:(NSNotification *)note {
    NSInteger index = self.clickedRow;
    NSString *focus = index >= 0 && index < (NSInteger)self.entries.count ? self.entries[index][@"id"] : nil;
    [self.surface emit:@"selection" key:self.identifier value:[self selectedIDs] focus:focus];
}
- (void)activate:(id)sender {
    if (self.selectedRow >= 0)
        [self.surface emit:@"double" key:self.identifier value:nil focus:nil];
}
- (void)keyDown:(NSEvent *)event {
    if (event.keyCode == 36 || event.keyCode == 76) [self activate:self]; else [super keyDown:event];
}
- (NSMenu *)menuForEvent:(NSEvent *)event {
    NSInteger index = [self rowAtPoint:[self convertPoint:event.locationInWindow fromView:nil]];
    if (!self.menuItems.count || index < 0) return nil;
    if (![self.selectedRowIndexes containsIndex:index])
        [self selectRowIndexes:[NSIndexSet indexSetWithIndex:index] byExtendingSelection:NO];
    [self.surface emit:@"selection" key:self.identifier value:self.selectedIDs focus:self.entries[index][@"id"]];
    NSMenu *menu = [[NSMenu alloc] initWithTitle:@""];
    menu.autoenablesItems = NO;
    for (NSArray *entry in self.menuItems) {
        NSMenuItem *item = [menu addItemWithTitle:entry[0] action:@selector(context:) keyEquivalent:@""];
        item.target = self;
        item.representedObject = entry[1];
    }
    return menu;
}
- (void)context:(NSMenuItem *)item {
    [self.surface emit:@"action" key:item.representedObject value:nil focus:nil];
}
@end

@implementation MWTagSurface
- (instancetype)initWithChrome:(MWChrome *)chrome rows:(NSArray *)rows serial:(NSInteger)serial {
    if (!(self = [super init])) return nil;
    _chrome = chrome;
    _serial = serial;
    _rows = [rows copy];
    _controls = [NSMutableDictionary new];
    _values = [NSMutableDictionary new];
    _outer = [MWImportScroll new];
    _outer.chrome = chrome;
    _outer.hasVerticalScroller = YES;
    _outer.hasHorizontalScroller = YES;
    _outer.autohidesScrollers = YES;
    _outer.drawsBackground = NO;
    _document = [MWFlipped new];
    _outer.documentView = _document;
    NSMutableArray *built = [NSMutableArray new];
    for (NSDictionary *row in _rows) {
        NSMutableArray *children = [NSMutableArray new];
        for (NSDictionary *item in row[@"items"]) {
            NSView *v = [self make:item];
            [_document addSubview:v];
            [children addObject:v];
        }
        [built addObject:children];
    }
    _views = built;
    _outer.postsFrameChangedNotifications = YES;
    [NSNotificationCenter.defaultCenter addObserver:self selector:@selector(resized:)
        name:NSViewFrameDidChangeNotification object:_outer];
    return self;
}
- (void)resized:(NSNotification *)note { [self relayout]; }
- (void)dealloc { [NSNotificationCenter.defaultCenter removeObserver:self]; }
- (void)emit:(NSString *)type key:(NSString *)key value:(id)value focus:(NSString *)focus {
    if (self.applying || !key.length) return;
    NSMutableDictionary *event = [@{@"type":type, @"key":key, @"sheet":@(self.serial)} mutableCopy];
    if (value) event[@"value"] = value;
    if (focus) event[@"focus"] = focus;
    NSData *data = [NSJSONSerialization dataWithJSONObject:event options:0 error:NULL];
    if (data) [self.chrome emit:[@"tagsEvent:" stringByAppendingString:[[NSString alloc] initWithData:data encoding:NSUTF8StringEncoding]]];
}
- (NSView *)make:(NSDictionary *)d {
    NSString *kind = d[@"kind"], *key = d[@"id"], *title = d[@"title"];
    NSView *view = nil, *control = nil;
    if ([kind isEqual:@"label"] || [kind isEqual:@"heading"]) {
        BOOL heading = [kind isEqual:@"heading"];
        NSTextField *text = MWLabel(title, heading ? 25 : 13, heading ? NSFontWeightBold : NSFontWeightRegular,
                                     heading ? NSColor.labelColor : NSColor.secondaryLabelColor);
        text.lineBreakMode = NSLineBreakByTruncatingTail;
        view = control = text;
    } else if ([kind isEqual:@"button"] || [kind isEqual:@"toggle"]) {
        NSButton *b = [kind isEqual:@"toggle"] ? [NSButton checkboxWithTitle:title target:self action:@selector(changed:)] :
            [NSButton buttonWithTitle:title target:self action:@selector(clicked:)];
        if (self.serial && [key isEqual:@"close"]) b.keyEquivalent = @"\033";
        if ([d[@"symbol"] length]) {
            b.image = [NSImage imageWithSystemSymbolName:d[@"symbol"] accessibilityDescription:nil];
            b.imagePosition = NSImageLeading;
        }
        if ([key isEqual:@"saveFields"] || [key isEqual:@"saveLyrics"] || [key isEqual:@"apply"]) {
            b.bezelColor = NSColor.controlAccentColor;
        }
        view = control = b;
    } else if ([kind isEqual:@"field"] || [kind isEqual:@"combo"]) {
        NSTextField *f;
        if ([kind isEqual:@"combo"]) {
            NSComboBox *box = [NSComboBox new];
            [box addItemsWithObjectValues:d[@"choices"]];
            box.completes = NO;
            box.delegate = self;
            f = box;
        } else f = [NSTextField new];
        f.delegate = self;
        f.placeholderString = title;
        view = control = f;
    } else if ([kind isEqual:@"segments"]) {
        NSSegmentedControl *seg = [NSSegmentedControl segmentedControlWithLabels:d[@"choices"]
                       trackingMode:NSSegmentSwitchTrackingSelectOne target:self action:@selector(changed:)];
        seg.selectedSegment = 0;
        seg.segmentStyle = NSSegmentStyleRounded;
        for (NSInteger i=0; i<(NSInteger)[d[@"symbols"] count]; ++i)
            [seg setImage:[NSImage imageWithSystemSymbolName:d[@"symbols"][i] accessibilityDescription:nil] forSegment:i];
        view = control = seg;
    } else if ([kind isEqual:@"popup"] || [kind isEqual:@"checkmenu"]) {
        BOOL menu = [kind isEqual:@"checkmenu"];
        NSPopUpButton *pop = [[NSPopUpButton alloc] initWithFrame:NSZeroRect pullsDown:menu];
        if (menu) [pop addItemWithTitle:title];
        [pop addItemsWithTitles:d[@"choices"]];
        if (menu) {
            for (NSInteger i=1; i<pop.numberOfItems; ++i) {
                NSMenuItem *item = [pop itemAtIndex:i];
                item.target = self; item.action = @selector(clearField:); item.tag = i-1;
            }
        } else { pop.target = self; pop.action = @selector(changed:); }
        view = control = pop;
    } else if ([kind isEqual:@"image"] || [kind isEqual:@"symbol"]) {
        NSImageView *image = [NSImageView new];
        image.imageScaling = NSImageScaleProportionallyUpOrDown;
        if ([kind isEqual:@"symbol"]) {
            image.image = [NSImage imageWithSystemSymbolName:d[@"symbol"] accessibilityDescription:title];
            image.contentTintColor = NSColor.systemPinkColor;
        } else image.imageFrameStyle = NSImageFrameGrayBezel;
        if ([key isEqual:@"art"]) {
            NSTextField *placeholder = [MWTablePlaceholder labelWithString:@"暂无封面"];
            placeholder.textColor = NSColor.secondaryLabelColor;
            placeholder.translatesAutoresizingMaskIntoConstraints = NO;
            [image addSubview:placeholder];
            [NSLayoutConstraint activateConstraints:@[[placeholder.centerXAnchor constraintEqualToAnchor:image.centerXAnchor],
                [placeholder.centerYAnchor constraintEqualToAnchor:image.centerYAnchor]]];
        }
        view = control = image;
    } else if ([kind isEqual:@"table"]) {
        MWTagTable *table = [MWTagTable new];
        table.surface = self; table.entries = @[]; table.menuItems = d[@"menu"];
        table.dataSource = table; table.delegate = table; table.target = table; table.doubleAction = @selector(activate:);
        table.allowsMultipleSelection = [d[@"multiple"] boolValue];
        table.allowsColumnResizing = YES; table.usesAlternatingRowBackgroundColors = YES;
        table.columnAutoresizingStyle = NSTableViewLastColumnOnlyAutoresizingStyle;
        table.style = NSTableViewStyleInset;
        table.rowHeight = 25;
        NSInteger i = 0;
        for (NSArray *col in d[@"columns"]) {
            NSTableColumn *column = [[NSTableColumn alloc] initWithIdentifier:[@(i++) stringValue]];
            column.title = col[0]; column.minWidth = 55; column.width = [col[1] doubleValue];
            [table addTableColumn:column];
        }
        MWTableScroll *scroll = [MWTableScroll new];
        scroll.hasVerticalScroller = YES; scroll.hasHorizontalScroller = YES;
        scroll.autohidesScrollers = YES; scroll.borderType = NSBezelBorder;
        scroll.documentView = table;
        table.allowsColumnSelection = NO;
        table.usesAlternatingRowBackgroundColors = NO;
        NSString *empty = [key isEqual:@"tracks"] ? @"暂无音频文件，请选择文件或文件夹。" :
            [key isEqual:@"cueTracks"] ? @"选择 CUE 文件以查看分轨列表。" : [key isEqual:@"planTable"] ? @"暂无整理预览。" : @"暂无候选结果。";
        table.emptyLabel = MWEmptyLabel(scroll, empty);
        view = scroll; control = table;
    } else {
        NSScrollView *scroll = [NSTextView scrollableTextView];
        NSTextView *text = (NSTextView *)scroll.documentView;
        text.richText = NO; text.importsGraphics = NO; text.editable = [kind isEqual:@"text"]; text.selectable = YES;
        text.allowsUndo = text.editable; text.delegate = self; text.automaticQuoteSubstitutionEnabled = NO;
        text.automaticDashSubstitutionEnabled = NO; text.font = [NSFont systemFontOfSize:13];
        text.textContainerInset = NSMakeSize(6,5);
        text.drawsBackground = YES; text.backgroundColor = NSColor.textBackgroundColor;
        text.textColor = NSColor.textColor; text.insertionPointColor = NSColor.textColor;
        scroll.borderType = NSBezelBorder; scroll.autohidesScrollers = YES;
        view = scroll; control = text;
    }
    if (key.length) {
        control.identifier = key;
        [control setAccessibilityLabel:title.length ? title : key];
        self.controls[key] = control;
    }
    return view;
}
- (void)relayout {
    CGFloat width = MAX(1, self.outer.contentSize.width);
    CGFloat pad = 8, gap = 7, y = pad;
    for (NSUInteger i=0; i<self.rows.count; ++i) {
        NSDictionary *row = self.rows[i];
        BOOL hidden = [row[@"tab"] integerValue] >= 0 && [row[@"tab"] integerValue] != self.tab;
        NSArray *items = row[@"items"], *children = self.views[i];
        for (NSView *v in children) v.hidden = hidden;
        if (hidden) continue;
        NSMutableArray *widths = [NSMutableArray new];
        CGFloat free = width - 2 * pad - gap * MAX(0, (NSInteger)items.count - 1);
        CGFloat flex = 0;
        for (NSUInteger j=0; j<items.count; ++j) {
            NSDictionary *item = items[j];
            CGFloat weight = [item[@"flex"] doubleValue], w = [item[@"width"] doubleValue];
            NSView *v = children[j];
            if (!w && !weight) w = MAX(25, ceil(v.fittingSize.width) + 4);
            free -= w;
            [widths addObject:@(w)];
            flex += weight;
        }
        // Buttons wrap instead of overlapping at compact widths. Elastic fields take
        // a full remaining line when a fixed group already fills the viewport.
        CGFloat x = pad, h = [row[@"height"] doubleValue];
        for (NSUInteger j=0; j<items.count; ++j) {
            NSDictionary *item = items[j];
            NSView *v = children[j];
            CGFloat weight = [item[@"flex"] doubleValue], w = [widths[j] doubleValue];
            if (weight > 0) w += MAX(56, free * weight/flex);
            w = MIN(w, MAX(0, width-2*pad));
            if (x > pad + .5 && x+w > width-pad+1) { x = pad; y += h + 3; }
            BOOL regular = [v isKindOfClass:NSControl.class] && ![v isKindOfClass:NSImageView.class];
            CGFloat natural = regular ? MAX(18, ceil(v.fittingSize.height)) : h;
            CGFloat ch = MIN(h, natural);
            v.frame = NSMakeRect(x, y+floor((h-ch)/2), w, ch);
            x += w+gap;
        }
        y += h+5;
    }
    [self.document setFrameSize:NSMakeSize(width, MAX(self.outer.contentSize.height, y+pad))];
}
- (void)clicked:(NSControl *)sender { [self emit:@"action" key:sender.identifier value:nil focus:nil]; }
- (void)clearField:(NSMenuItem *)sender { [self emit:@"edit" key:@"clear" value:@(sender.tag) focus:nil]; }
- (void)changed:(NSControl *)sender {
    id value = sender.stringValue;
    if ([sender isKindOfClass:NSSegmentedControl.class]) value = @([(NSSegmentedControl *)sender selectedSegment]);
    else if ([sender isKindOfClass:NSPopUpButton.class]) value = [(NSPopUpButton *)sender titleOfSelectedItem];
    else if ([sender isKindOfClass:NSButton.class]) value = @([(NSButton *)sender state] == NSControlStateValueOn);
    [self emit:@"edit" key:sender.identifier value:value focus:nil];
    if ([sender isKindOfClass:NSSegmentedControl.class]) { self.tab = [value integerValue]; [self relayout]; }
}
- (void)controlTextDidChange:(NSNotification *)note {
    NSTextField *field = note.object;
    if (![(NSTextView *)field.currentEditor hasMarkedText]) [self emit:@"edit" key:field.identifier value:field.stringValue focus:nil];
}
- (void)controlTextDidEndEditing:(NSNotification *)note { [self controlTextDidChange:note]; }
- (void)comboBoxSelectionDidChange:(NSNotification *)note {
    NSComboBox *box = note.object;
    if (box.indexOfSelectedItem >= 0) [self emit:@"edit" key:box.identifier value:box.objectValueOfSelectedItem focus:nil];
}
- (void)textDidChange:(NSNotification *)note {
    NSTextView *text = note.object;
    if (!text.hasMarkedText) [self emit:@"edit" key:text.identifier value:text.string focus:nil];
}
- (void)textDidEndEditing:(NSNotification *)note { [self textDidChange:note]; }
- (void)apply:(NSDictionary *)payload {
    self.applying = YES;
    NSDictionary *values = payload[@"values"];
    for (NSString *key in values) {
        id value = values[key], view = self.controls[key];
        self.values[key] = value;
        if ([key hasPrefix:@"enabled."]) { [(NSControl *)self.controls[[key substringFromIndex:8]] setEnabled:[value boolValue]]; continue; }
        if ([key isEqual:@"multiple"]) {
            for (NSString *fid in self.controls) if ([fid hasPrefix:@"tag."])
                [(NSTextField *)self.controls[fid] setPlaceholderString:[value boolValue] ? @"保持各曲目原值" : [self.controls[fid] accessibilityLabel]];
        } else if ([view isKindOfClass:NSSegmentedControl.class]) {
            [(NSSegmentedControl *)view setSelectedSegment:[value integerValue]];
            if (self.tab != [value integerValue]) { self.tab = [value integerValue]; [self relayout]; }
        } else if ([view isKindOfClass:NSPopUpButton.class]) {
            NSPopUpButton *pop = view;
            if ([key isEqual:@"clear"]) {
                for (NSInteger i=0; i<(NSInteger)[value count]; ++i) [pop itemAtIndex:i+1].state = [value[i] boolValue] ? NSControlStateValueOn : NSControlStateValueOff;
            } else [pop selectItemWithTitle:[value description]];
        } else if ([view isKindOfClass:NSButton.class]) {
            [(NSButton *)view setState:[value boolValue] ? NSControlStateValueOn : NSControlStateValueOff];
        } else if ([view isKindOfClass:NSImageView.class]) {
            NSData *data = [[NSData alloc] initWithBase64EncodedString:[value description] options:0];
            NSImage *image = data.length ? [[NSImage alloc] initWithData:data] : nil;
            [(NSImageView *)view setImage:image];
            if ([key isEqual:@"art"]) {
                for (NSView *label in [(NSImageView *)view subviews]) if ([label isKindOfClass:MWTablePlaceholder.class]) label.hidden = image != nil;
                [view setAccessibilityLabel:image ? @"专辑封面" : @"暂无封面"];
            }
        } else if ([view isKindOfClass:NSTextView.class]) {
            NSTextView *text = view;
            if (![text.string isEqual:value] && !text.hasMarkedText) { text.string = [value description]; [text.undoManager removeAllActionsWithTarget:text]; }
        } else if ([view isKindOfClass:NSTextField.class]) {
            NSTextField *f = view;
            if (![f.stringValue isEqual:[value description]] && ![(NSTextView *)f.currentEditor hasMarkedText]) f.stringValue = [value description];
            if (!f.editable) f.toolTip = f.stringValue;
        }
    }
    for (NSString *key in payload[@"rows"]) {
        MWTagTable *table = (MWTagTable *)self.controls[key];
        table.entries = payload[@"rows"][key];
        table.emptyLabel.hidden = table.entries.count != 0;
        table.usesAlternatingRowBackgroundColors = table.entries.count != 0;
        [table reloadData];
    }
    for (NSString *key in payload[@"selections"]) {
        [(MWTagTable *)self.controls[key] selectIDs:payload[@"selections"][key]];
    }
    if (payload[@"busy"]) {
        BOOL busy = [payload[@"busy"] boolValue];
        for (NSString *key in self.controls) {
            NSView *view = self.controls[key];
            if ([view isKindOfClass:NSButton.class] && ![view isKindOfClass:NSPopUpButton.class])
                [(NSButton *)view setEnabled:[key isEqual:@"stop"] ? busy : !busy || [key isEqual:@"reveal"]];
        }
    }
    self.applying = NO;
}
- (NSDictionary *)snapshot {
    NSMutableDictionary *classes = [NSMutableDictionary new], *shown = [NSMutableDictionary new], *tables = [NSMutableDictionary new];
    for (NSString *key in self.controls) {
        NSView *v = self.controls[key];
        classes[key] = NSStringFromClass(v.class);
        shown[key] = @(!self.outer.hidden && !v.hiddenOrHasHiddenAncestor);
        if ([v isKindOfClass:MWTagTable.class]) {
            MWTagTable *t = (MWTagTable *)v;
            NSMutableArray *actions = [NSMutableArray new];
            for (NSArray *item in t.menuItems) [actions addObject:item[1]];
            tables[key] = @{@"count":@(t.numberOfRows), @"selection":t.selectedIDs, @"columns":@(t.tableColumns.count),
                            @"first":t.entries.firstObject ?: @{}, @"menu":actions};
        }
    }
    NSMutableDictionary *values = [self.values mutableCopy];
    NSMutableDictionary *imagePixels = [NSMutableDictionary dictionary];
    for (NSString *key in self.controls) {
        NSView *v = self.controls[key];
        if ([v isKindOfClass:NSTextView.class]) values[key] = [(NSTextView *)v string];
        if ([v isKindOfClass:NSTextField.class]) values[key] = [(NSTextField *)v stringValue];
        if ([v isKindOfClass:NSImageView.class]) {
            NSImage *art = [(NSImageView *)v image];
            values[key] = art ? @YES : @NO;
            imagePixels[key] = MWArtworkPixels(art);
        }
    }
    return @{@"classes":classes, @"shown":shown, @"tables":tables, @"values":values, @"image_pixels":imagePixels, @"tab":@(self.tab),
             @"visible":@(!self.outer.hidden && self.outer.window != nil), @"viewport":MWRect(self.outer.frame)};
}
- (BOOL)press:(NSDictionary *)event {
    NSString *key = event[@"key"], *kind = event[@"type"];
    id v = self.controls[key], value = event[@"value"];
    if ([kind isEqual:@"fileURLs"] && [value isKindOfClass:NSArray.class]) {
        // Smoke tests use a private pasteboard, never the user's clipboard.
        NSPasteboard *board = [NSPasteboard pasteboardWithUniqueName];
        NSMutableArray *urls = [NSMutableArray new];
        for (NSString *path in value) [urls addObject:[NSURL fileURLWithPath:path]];
        BOOL ok = [board writeObjects:urls] && [self.outer importFiles:board];
        [board releaseGlobally];
        return ok;
    }
    if (!v || self.outer.hidden) return NO;
    if ([kind isEqual:@"action"] && [v isKindOfClass:NSButton.class] && [v isEnabled]) { [v performClick:nil]; return YES; }
    if ([kind isEqual:@"selection"] && [v isKindOfClass:MWTagTable.class]) { [(MWTagTable *)v selectIDs:value]; return YES; }
    if ([kind isEqual:@"double"] && [v isKindOfClass:MWTagTable.class]) { [(MWTagTable *)v activate:nil]; return YES; }
    if ([kind isEqual:@"context"] && [v isKindOfClass:MWTagTable.class]) {
        MWTagTable *t = v;
        for (NSArray *item in t.menuItems) if ([item[1] isEqual:value]) {
            NSMenuItem *entry = [NSMenuItem new]; entry.representedObject = value; [t context:entry]; return YES;
        }
    }
    if ([kind isEqual:@"edit"]) {
        if ([v isKindOfClass:NSSegmentedControl.class]) { [(NSSegmentedControl *)v setSelectedSegment:[value integerValue]]; [self changed:v]; }
        else if ([v isKindOfClass:NSTextView.class] && [v isEditable]) { [(NSTextView *)v setString:value]; [self textDidChange:[NSNotification notificationWithName:NSTextDidChangeNotification object:v]]; }
        else if ([v isKindOfClass:NSTextField.class] && [v isEditable]) { [(NSTextField *)v setStringValue:value]; [self controlTextDidChange:[NSNotification notificationWithName:NSControlTextDidChangeNotification object:v]]; }
        else if ([v isKindOfClass:NSButton.class] && ![v isKindOfClass:NSPopUpButton.class]) { [(NSButton *)v setState:[value boolValue] ? NSControlStateValueOn : NSControlStateValueOff]; [self changed:v]; }
        else if ([v isKindOfClass:NSPopUpButton.class] && ![key isEqual:@"clear"]) { [(NSPopUpButton *)v selectItemWithTitle:value]; [self changed:v]; }
        else return NO;
        return YES;
    }
    return NO;
}
@end

@interface MWTagHost : NSObject
@property (strong) MWTagSurface *main, *sheet;
@property (strong) NSPanel *panel;
@property (strong) NSData *snapshotData;
@end
@implementation MWTagHost
@end

void *mw_tags_attach(void *handle, const char *spec) {
    MWChrome *chrome = (__bridge MWChrome *)handle;
    NSArray *rows = [NSJSONSerialization JSONObjectWithData:[MWText(spec) dataUsingEncoding:NSUTF8StringEncoding] options:0 error:NULL];
    if (!chrome.window || ![rows isKindOfClass:NSArray.class]) return NULL;
    MWTagHost *host = [MWTagHost new];
    host.main = [[MWTagSurface alloc] initWithChrome:chrome rows:rows serial:0];
    [host.main.outer allowFileURLs:@"tags"];
    host.main.outer.hidden = YES;
    [chrome.window.contentView addSubview:host.main.outer positioned:NSWindowAbove relativeTo:nil];
    return (__bridge_retained void *)host;
}
void mw_tags_layout(void *handle, double x, double y, double w, double h, double rw, double rh) {
    MWTagSurface *page = ((__bridge MWTagHost *)handle).main;
    BOOL show = rw > 0 && rh > 0 && w > 1 && h > 1;
    page.outer.hidden = !show;
    if (show) {
        page.outer.frame = MWParentFrame(page.chrome.window.contentView, NSMakeRect(x,y,w,h), rw,rh);
        [page relayout];
    }
}
void mw_tags_state(void *handle, const char *json) {
    MWTagHost *host = (__bridge MWTagHost *)handle;
    NSDictionary *payload = MWTableJSON(json);
    if ([payload[@"sheet"] integerValue]) {
        if (host.sheet.serial == [payload[@"sheet"] integerValue]) [host.sheet apply:payload];
    } else [host.main apply:payload];
}
static void MWCloseTagSheet(MWTagHost *host) {
    if (host.panel) {
        [host.panel.sheetParent endSheet:host.panel];
        [host.panel orderOut:nil];
        host.sheet = nil; host.panel = nil;
    }
}
void mw_tags_sheet(void *handle, const char *json) {
    MWTagHost *host = (__bridge MWTagHost *)handle;
    NSDictionary *payload = MWTableJSON(json);
    MWCloseTagSheet(host);
    if (![payload[@"spec"] isKindOfClass:NSArray.class]) return;
    NSWindow *window = host.main.chrome.window;
    NSRect frame = NSMakeRect(0, 0, MIN(710, MAX(420, NSWidth(window.frame)-25)), MIN(505, MAX(310, NSHeight(window.frame)-85)));
    NSPanel *panel = [[NSPanel alloc] initWithContentRect:frame styleMask:NSWindowStyleMaskTitled|NSWindowStyleMaskResizable
                       backing:NSBackingStoreBuffered defer:NO];
    panel.title = payload[@"title"]; panel.releasedWhenClosed = NO;
    MWTagSurface *page = [[MWTagSurface alloc] initWithChrome:host.main.chrome rows:payload[@"spec"] serial:[payload[@"serial"] integerValue]];
    panel.contentView = page.outer;
    host.panel = panel; host.sheet = page;
    [page relayout]; [page apply:payload];
    [window beginSheet:panel completionHandler:nil];
}
const char *mw_tags_snapshot(void *handle) {
    MWTagHost *host = (__bridge MWTagHost *)handle;
    NSMutableDictionary *data = [host.main.snapshot mutableCopy];
    if (host.sheet) data[@"sheet"] = host.sheet.snapshot;
    host.snapshotData = [NSJSONSerialization dataWithJSONObject:data options:0 error:NULL];
    NSMutableData *terminated = [host.snapshotData mutableCopy];
    const char zero = 0; [terminated appendBytes:&zero length:1]; host.snapshotData = terminated;
    return host.snapshotData.bytes;
}
int mw_tags_press(void *handle, const char *json) {
    MWTagHost *host = (__bridge MWTagHost *)handle;
    NSDictionary *event = MWTableJSON(json);
    return [([event[@"sheet"] boolValue] ? host.sheet : host.main) press:event] ? 1 : 0;
}
void mw_tags_detach(void *handle) {
    MWTagHost *host = (__bridge_transfer MWTagHost *)handle;
    MWCloseTagSheet(host);
    [host.main.outer removeFromSuperview];
}
