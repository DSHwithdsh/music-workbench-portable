// Discovery and the shared download-output controls live in the Aqua window.
@class MWDiscovery;
@protocol MWCatalogMenuTarget <NSObject>
- (NSMenu *)catalogMenuForRow:(NSInteger)row;
@end
@interface MWCatalogTable : NSTableView
@end
@implementation MWCatalogTable
- (void)keyDown:(NSEvent *)event {
    NSEventModifierFlags mods = event.modifierFlags & (NSEventModifierFlagCommand | NSEventModifierFlagOption | NSEventModifierFlagControl | NSEventModifierFlagShift);
    BOOL enter = event.keyCode == 36 || event.keyCode == 76;
    BOOL queue = (enter && mods == NSEventModifierFlagCommand) || (event.keyCode == 49 && !mods);
    if ((enter && !mods) || queue) {
        if (self.selectedRow >= 0 && !event.isARepeat && !self.window.attachedSheet)
            [self sendAction:queue ? @selector(queueSelection:) : @selector(expandSelection:) to:self.target];
        return;
    }
    [super keyDown:event];
}
- (NSMenu *)menuForEvent:(NSEvent *)event {
    NSInteger row = [self rowAtPoint:[self convertPoint:event.locationInWindow fromView:nil]];
    if (row < 0) return nil;
    if (![self.selectedRowIndexes containsIndex:row])
        [self selectRowIndexes:[NSIndexSet indexSetWithIndex:row] byExtendingSelection:NO];
    return [(id<MWCatalogMenuTarget>)self.target catalogMenuForRow:row];
}
@end

@interface MWDiscoverySurface : MWFlipped
@end
@implementation MWDiscoverySurface
- (BOOL)isOpaque { return YES; }
- (void)drawRect:(NSRect)rect { [NSColor.windowBackgroundColor setFill]; NSRectFill(NSIntersectionRect(rect,self.bounds)); }
@end

@interface MWDiscovery : NSObject <NSTableViewDelegate,NSTableViewDataSource,MWCatalogMenuTarget>
@property (weak) MWChrome *chrome;
@property (strong) MWDiscoverySurface *page, *footer;
@property (strong) NSTableView *table;
@property (strong) MWTableScroll *scroll;
@property (strong) NSImageView *cover, *headingIcon;
@property (strong) NSTextField *heading,*kind,*title,*artist,*detail,*note,*hint,*phase,*outputLabel,*empty;
@property (strong) NSButton *album,*tracks,*open,*library,*stop;
@property (strong) NSArray<NSButton *> *radios;
@property (strong) NSProgressIndicator *progress;
@property (copy) NSArray *rows;
@property (strong) NSData *buffer;
@property BOOL applying;
@property CGFloat lastTableWidth;
@end

@implementation MWDiscovery
- (NSTextField *)label:(NSString *)value size:(CGFloat)size weight:(NSFontWeight)weight
                color:(NSColor *)color parent:(NSView *)parent {
    NSTextField *field = MWLabel(value,size,weight,color);
    [parent addSubview:field];
    return field;
}
- (NSButton *)button:(NSString *)title symbol:(NSString *)symbol key:(NSString *)key parent:(NSView *)view {
    NSButton *b = [NSButton buttonWithTitle:title target:self action:@selector(activate:)];
    b.identifier = key;
    b.bezelStyle = NSBezelStyleRounded;
    b.image = MWSymbol(symbol,13,NSFontWeightRegular);
    b.imagePosition = NSImageLeading;
    b.imageHugsTitle = YES;
    [b setAccessibilityLabel:title];
    [view addSubview:b];
    return b;
}
- (instancetype)initWithChrome:(MWChrome *)c {
    if (!(self = [super init])) return nil;
    _chrome = c;
    _page = [MWDiscoverySurface new]; _footer = [MWDiscoverySurface new];
    for (NSView *view in @[_page,_footer]) {
        view.clipsToBounds = YES;
        view.hidden = YES;
        [c.window.contentView addSubview:view positioned:NSWindowAbove relativeTo:nil];
    }
    _headingIcon = [NSImageView imageViewWithImage:MWSymbol(@"magnifyingglass",21,NSFontWeightMedium)];
    _headingIcon.contentTintColor = NSColor.controlAccentColor;
    [_page addSubview:_headingIcon];
    _heading = [self label:@"搜索发现" size:27 weight:NSFontWeightBold color:NSColor.labelColor parent:_page];
    _kind = [self label:@"" size:12 weight:NSFontWeightMedium color:NSColor.secondaryLabelColor parent:_page];
    _title = [self label:@"" size:23 weight:NSFontWeightSemibold color:NSColor.labelColor parent:_page];
    _artist = [self label:@"" size:14 weight:NSFontWeightRegular color:NSColor.secondaryLabelColor parent:_page];
    _detail = [self label:@"" size:12 weight:NSFontWeightRegular color:NSColor.secondaryLabelColor parent:_page];
    _cover = [NSImageView imageViewWithImage:MWSymbol(@"music.note",52,NSFontWeightLight)];
    _cover.imageScaling = NSImageScaleProportionallyUpOrDown;
    [_cover setAccessibilityLabel:@"专辑封面"];
    [_page addSubview:_cover];
    _album = [self button:@"下载整张专辑" symbol:@"arrow.down.circle" key:@"album" parent:_page];
    _tracks = [self button:@"下载选中曲目" symbol:@"arrow.down" key:@"tracks" parent:_page];
    _open = [self button:@"在 Apple Music 中打开" symbol:@"arrow.up.right.square" key:@"open" parent:_page];
    _note = [self label:@"搜索结果" size:12 weight:NSFontWeightMedium color:NSColor.secondaryLabelColor parent:_page];
    _hint = [self label:@"回车查看曲目 · 空格或 ⌘↩ 加入队列" size:11 weight:NSFontWeightRegular color:NSColor.secondaryLabelColor parent:_page];
    _table = [MWCatalogTable new];
    _table.delegate = self; _table.dataSource = self; _table.target = self;
    _table.style = NSTableViewStyleFullWidth;
    _table.columnAutoresizingStyle = NSTableViewNoColumnAutoresizing;
    _table.intercellSpacing = NSMakeSize(4, 2);
    _table.doubleAction = @selector(expand:);
    _table.allowsMultipleSelection = YES;
    _table.allowsColumnReordering = NO;
    _table.rowSizeStyle = NSTableViewRowSizeStyleMedium;
    _table.usesAlternatingRowBackgroundColors = YES;
    [_table setAccessibilityLabel:@"搜索结果"];
    NSArray *names = @[@"#", @"名称", @"艺人", @"专辑", @"时长"];
    for (NSInteger idx=0; idx<5; idx++) {
        NSTableColumn *col = [[NSTableColumn alloc] initWithIdentifier:[@(idx) stringValue]];
        col.title = names[idx]; col.minWidth = idx==0 ? 27 : 36;
        if (idx==4) col.headerCell.alignment = NSTextAlignmentRight;
        [_table addTableColumn:col];
    }
    NSMenu *menu = [NSMenu new];
    for (NSArray *pair in @[@[@"下载选中曲目 / 专辑",@"queueSelected"],@[@"查看曲目 / 在 Apple Music 中打开",@"viewSelected"],@[@"复制 Apple Music 链接",@"copy"]]) {
        NSMenuItem *item = [menu addItemWithTitle:pair[0] action:@selector(menuAction:) keyEquivalent:@""];
        item.target = self; item.representedObject = pair[1];
    }
    _table.menu = menu;
    _scroll = [MWTableScroll new]; _scroll.hasVerticalScroller = YES; _scroll.autohidesScrollers = YES;
    _scroll.documentView = _table; [_page addSubview:_scroll];
    _empty = MWEmptyLabel(_scroll, @"搜索歌曲、艺人、专辑或链接以查看结果。");
    _outputLabel = [self label:@"下载输出" size:12 weight:NSFontWeightSemibold color:NSColor.secondaryLabelColor parent:_footer];
    NSMutableArray *radios = [NSMutableArray array];
    for (NSArray *pair in @[@[@"FLAC + AAC",@"both"],@[@"FLAC",@"flac"],@[@"AAC-LC 256k",@"aac"],@[@"仅 ALAC",@"none"],@[@"转码预设",@"active"]]) {
        NSButton *radio = [NSButton radioButtonWithTitle:pair[0] target:self action:@selector(changedOutput:)];
        [radio setAccessibilityRole:NSAccessibilityRadioButtonRole];
        [radio setAccessibilityLabel:pair[0]];
        radio.identifier = pair[1]; [_footer addSubview:radio]; [radios addObject:radio];
    }
    _radios = radios;
    _library = [self button:@"打开音乐库" symbol:@"music.note.list" key:@"library" parent:_footer];
    _stop = [self button:@"完成当前曲目后停止" symbol:@"stop.circle" key:@"stop" parent:_footer];
    _phase = [self label:@"" size:12 weight:NSFontWeightRegular color:NSColor.secondaryLabelColor parent:_footer];
    _progress = [NSProgressIndicator new]; _progress.style = NSProgressIndicatorStyleBar;
    [_footer addSubview:_progress]; _rows = @[];
    return self;
}
- (NSArray *)selection {
    NSMutableArray *selected = [NSMutableArray array];
    [self.table.selectedRowIndexes enumerateIndexesUsingBlock:^(NSUInteger i, BOOL *stop) {
        if (i<self.rows.count) [selected addObject:self.rows[i][@"id"]];
    }];
    return selected;
}
- (void)emit:(NSString *)type value:(NSString *)value {
    [self emit:type value:value focusRow:self.table.selectedRow];
}
- (void)emit:(NSString *)type value:(NSString *)value focusRow:(NSInteger)row {
    if (self.applying || self.chrome.window.attachedSheet) return;
    NSMutableDictionary *msg = [@{@"type":type} mutableCopy];
    if (value) msg[@"value"] = value;
    if (!self.page.hidden) {
        msg[@"ids"] = [self selection];
        if (row >= 0 && (NSUInteger)row < self.rows.count && [self.table.selectedRowIndexes containsIndex:row])
            msg[@"focus"] = self.rows[row][@"id"];
    }
    NSData *json = [NSJSONSerialization dataWithJSONObject:msg options:0 error:NULL];
    [self.chrome emit:[@"discoverEvent:" stringByAppendingString:[[NSString alloc] initWithData:json encoding:NSUTF8StringEncoding]]];
}
- (void)activate:(NSButton *)b { [self emit:b.identifier value:nil]; }
- (void)changedOutput:(NSButton *)b { [self emit:@"output" value:b.identifier]; }
- (void)expandSelection:(id)sender { if (self.table.selectedRow >= 0) [self emit:@"expand" value:nil]; }
- (void)queueSelection:(id)sender { if (self.table.selectedRow >= 0) [self emit:@"queueSelected" value:nil]; }
- (void)expand:(id)sender {
    NSInteger row = self.table.clickedRow;
    if (row >= 0 && [self.table.selectedRowIndexes containsIndex:row])
        [self emit:@"expand" value:nil focusRow:row];
}
- (NSMenu *)catalogMenuForRow:(NSInteger)row {
    if (row < 0 || (NSUInteger)row >= self.rows.count || ![self.table.selectedRowIndexes containsIndex:row]) return nil;
    NSMenu *menu = [self.table.menu copy];
    NSArray *ids = [self selection];
    for (NSMenuItem *item in menu.itemArray) {
        item.target = self;
        item.representedObject = @{@"type":item.representedObject, @"ids":ids, @"focus":self.rows[row][@"id"]};
    }
    return menu;
}
- (void)menuAction:(NSMenuItem *)item {
    id context = item.representedObject;
    // The original menu is also used by keyboard copy, without a mouse context.
    if ([context isKindOfClass:NSString.class]) { [self emit:context value:nil]; return; }
    if (self.page.hidden || ![[self selection] isEqual:context[@"ids"]]) return;
    NSUInteger row = [self.rows indexOfObjectPassingTest:^BOOL(NSDictionary *entry, NSUInteger idx, BOOL *stop) {
        return [entry[@"id"] isEqual:context[@"focus"]];
    }];
    if (row != NSNotFound && [self.table.selectedRowIndexes containsIndex:row])
        [self emit:context[@"type"] value:nil focusRow:(NSInteger)row];
}
- (NSInteger)numberOfRowsInTableView:(NSTableView *)table { return self.rows.count; }
- (NSView *)tableView:(NSTableView *)table viewForTableColumn:(NSTableColumn *)col row:(NSInteger)row {
    NSTableCellView *cell = [table makeViewWithIdentifier:col.identifier owner:self];
    if (!cell) {
        cell = [NSTableCellView new]; cell.identifier = col.identifier;
        NSTextField *field = MWLabel(@"",13,NSFontWeightRegular,NSColor.labelColor);
        field.alignment = col.identifier.integerValue==4 ? NSTextAlignmentRight : NSTextAlignmentLeft;
        field.autoresizingMask = NSViewWidthSizable | NSViewMinYMargin | NSViewMaxYMargin;
        cell.textField = field; [cell addSubview:field];
    }
    NSString *value = [self.rows[row][@"values"][col.identifier.integerValue] description];
    cell.textField.stringValue = value; cell.toolTip = value;
    cell.textField.frame = NSMakeRect(2,2,MAX(1,col.width-4),18);
    return cell;
}
- (void)tableViewSelectionDidChange:(NSNotification *)n { [self emit:@"select" value:nil]; }
- (void)layoutPage {
    CGFloat w = NSWidth(self.page.bounds), h = NSHeight(self.page.bounds);
    CGFloat pad = w<680 ? 14 : 24, available = MAX(1,w-2*pad);
    self.headingIcon.frame = NSMakeRect(pad,11,25,35); self.heading.frame = NSMakeRect(pad+33,10,available-33,37);
    CGFloat art = MIN(146,MAX(68,MIN(w*.16,h*.24)));
    CGFloat x = pad+art+17, textW = MAX(1,w-pad-x), y = 56;
    self.cover.frame = NSMakeRect(pad,y,art,art);
    for (NSTextField *field in @[self.kind,self.title,self.artist,self.detail]) {
        CGFloat size = field == self.title ? 33 : 19;
        field.frame = NSMakeRect(x,y,textW,size);
        if (field.stringValue.length) y += size + 1;
    }
    CGFloat bx = x, by=y+6;
    for (NSButton *btn in @[self.album,self.tracks,self.open]) {
        CGFloat bw = MIN(textW,ceil(btn.fittingSize.width)+2);
        if (bx>x && bx+bw>w-pad) { bx=x; by+=30; }
        btn.frame = NSMakeRect(bx,by,bw,28); bx+=bw+5;
    }
    y = MAX(56+art,by+28)+9;
    self.note.frame = NSMakeRect(pad,y,available,18); y+=22;
    self.scroll.frame = NSMakeRect(pad,y,available,MAX(1,h-y-30));
    self.hint.frame = NSMakeRect(pad,MAX(y,h-26),available,19);
    // Leave enough room for an always-visible scrollbar and the inset table's margins.
    CGFloat tw=MAX(160,self.scroll.contentSize.width-20-self.table.intercellSpacing.width*5), remain=tw-88;
    if (tw == self.lastTableWidth) return;
    self.lastTableWidth = tw;
    NSArray *widths = @[@34,@(floor(remain*.44)),@(floor(remain*.24)),@(floor(remain*.32)),@54];
    for (NSUInteger i=0;i<widths.count;i++) self.table.tableColumns[i].width = [widths[i] doubleValue];
}
- (void)layoutFooter {
    CGFloat w=NSWidth(self.footer.bounds), pad=12, edge=w-pad;
    CGFloat lw=ceil(self.library.fittingSize.width)+2;
    self.library.frame=NSMakeRect(edge-lw,2,lw,26);
    self.outputLabel.frame=NSMakeRect(pad,6,58,19);
    CGFloat x=pad+62, y=2;
    for (NSButton *b in self.radios) {
        CGFloat bw = ceil(b.fittingSize.width)+3;
        if (x+bw>(y==2 ? edge-lw-5 : edge)) { x=pad; y=26; }
        bw=MIN(bw,MAX(24,edge-x));
        b.frame=NSMakeRect(x,y,bw,22); x+=bw+7;
    }
    CGFloat sw=ceil(self.stop.fittingSize.width)+2, yy=y+26;
    self.stop.frame=NSMakeRect(edge-sw,yy,sw,25);
    self.phase.frame=NSMakeRect(pad,yy+1,MAX(10,edge-pad-sw-8),18);
    self.progress.frame=NSMakeRect(pad,yy+19,MAX(10,edge-pad-sw-8),6);
}
- (void)apply:(NSDictionary *)s {
    self.applying=YES;
    if (s[@"rows"]) {
        self.rows=s[@"rows"];
        self.table.usesAlternatingRowBackgroundColors=self.rows.count != 0;
        [self.table reloadData];
    }
    self.empty.hidden=self.rows.count != 0;
    if (!self.empty.hidden) {
        self.empty.stringValue=[s[@"note"] length] && ![s[@"note"] isEqual:@"搜索结果"] ? s[@"note"] : @"搜索歌曲、艺人、专辑或链接以查看结果。";
        self.empty.toolTip=self.empty.stringValue;
    }
    if (s[@"selected"]) {
        NSSet *selected=[NSSet setWithArray:s[@"selected"]];
        NSIndexSet *ids=[self.rows indexesOfObjectsPassingTest:^BOOL(NSDictionary *row, NSUInteger i, BOOL *stop) {
            return [selected containsObject:row[@"id"]];
        }];
        if (![self.table.selectedRowIndexes isEqual:ids]) [self.table selectRowIndexes:ids byExtendingSelection:NO];
    }
    if (s[@"title"]) {
        self.title.stringValue=s[@"title"]; self.artist.stringValue=s[@"artist"]; self.kind.stringValue=s[@"kind"];
        self.detail.stringValue=s[@"detail"]; self.note.stringValue=s[@"note"];
        self.album.title=s[@"album_title"]; [self.album setAccessibilityLabel:self.album.title];
        self.album.enabled=[s[@"album_enabled"] boolValue];
        self.tracks.enabled=[s[@"tracks_enabled"] boolValue];
        if (s[@"cover"]) {
            NSData *png=[[NSData alloc] initWithBase64EncodedString:s[@"cover"] options:0];
            self.cover.image=(png.length ? [[NSImage alloc] initWithData:png] : nil) ?: MWSymbol(@"music.note",52,NSFontWeightLight);
        }
        [self layoutPage];
    }
    self.radios.lastObject.title=[s[@"preset"] length] ? s[@"preset"] : @"转码预设";
    [self.radios.lastObject setAccessibilityLabel:self.radios.lastObject.title];
    for (NSButton *radio in self.radios) {
        radio.state=[radio.identifier isEqual:s[@"output"]] ? NSControlStateValueOn : NSControlStateValueOff;
        radio.enabled=[s[@"output_enabled"] boolValue]; radio.toolTip=radio.title;
    }
    if ([s[@"stop_title"] length]) { self.stop.title=s[@"stop_title"]; [self.stop setAccessibilityLabel:self.stop.title]; }
    self.phase.stringValue=s[@"phase"]; self.stop.enabled=[s[@"stop_enabled"] boolValue];
    BOOL animate=[s[@"busy"] boolValue] && [s[@"indeterminate"] boolValue];
    self.progress.hidden=![s[@"busy"] boolValue]; self.progress.indeterminate=animate;
    if (animate) [self.progress startAnimation:nil]; else { [self.progress stopAnimation:nil];
        self.progress.maxValue=MAX(1,[s[@"maximum"] doubleValue]); self.progress.doubleValue=[s[@"progress"] doubleValue]; }
    [self layoutFooter]; self.applying=NO;
}
@end

void *mw_discover_attach(void *owner) {
    MWChrome *c=(__bridge MWChrome *)owner;
    return c.window && NSThread.isMainThread ? (__bridge_retained void *)[[MWDiscovery alloc] initWithChrome:c] : NULL;
}
void mw_discover_layout(void *handle, int footer, double x,double y,double w,double h,double rw,double rh) {
    MWDiscovery *d=(__bridge MWDiscovery *)handle;
    NSView *v=footer ? d.footer : d.page;
    v.hidden=w<=1 || h<=1 || rw<=1 || rh<=1;
    if (!v.hidden) {
        v.frame=MWParentFrame(d.chrome.window.contentView,NSMakeRect(x,y,w,h),rw,rh);
        if (footer) [d layoutFooter]; else [d layoutPage];
    }
}
void mw_discover_set(void *handle,const char *json) {
    NSDictionary *s=[NSJSONSerialization JSONObjectWithData:[MWText(json) dataUsingEncoding:NSUTF8StringEncoding] options:0 error:NULL];
    if (s) [(__bridge MWDiscovery *)handle apply:s];
}
const char *mw_discover_snapshot(void *handle) {
    MWDiscovery *d=(__bridge MWDiscovery *)handle;
    NSMutableArray *radios=[NSMutableArray array];
    for (NSButton *b in d.radios) {
        NSMutableDictionary *info=[MWControlInfo(b,b.title) mutableCopy];
        info[@"id"]=b.identifier; info[@"on"]=@(b.state==NSControlStateValueOn);
        id element = NSAccessibilityUnignoredDescendant(b);
        NSString *role = [element respondsToSelector:@selector(accessibilityRole)] ? [element accessibilityRole] : nil;
        info[@"system_radio"] = @([b.accessibilityRole isEqual:NSAccessibilityRadioButtonRole] ||
                                 [role isEqual:NSAccessibilityRadioButtonRole] ||
                                 [[b.cell accessibilityRole] isEqual:NSAccessibilityRadioButtonRole]);
        info[@"class"] = NSStringFromClass(b.class);
        info[@"role"] = role ?: b.accessibilityRole ?: @"";
        [radios addObject:info];
    }
    NSDictionary *s=@{@"visible":@(!d.page.hidden),@"footer_visible":@(!d.footer.hidden),
        @"radios":radios,@"backing_scale":@(d.chrome.window.backingScaleFactor),
        @"table":[d.table isKindOfClass:NSTableView.class] ? @"NSTableView" : @"",
        @"cover":NSStringFromClass(d.cover.class), @"cover_pixels":MWArtworkPixels(d.cover.image),
        @"empty_frame":MWRect(d.empty.frame), @"body_frame":MWRect(d.scroll.contentView.frame),
        @"header_frame":MWRect([d.table.headerView convertRect:d.table.headerView.bounds toView:d.scroll]),
        @"title":d.title.stringValue,@"empty_text":d.empty.hidden ? @"" : d.empty.stringValue,@"selected":[d selection],
        @"rows":@(d.table.numberOfRows),@"menu":d.table.menu.itemArray.count ? [d.table.menu.itemArray valueForKey:@"title"] : @[],
        @"album":MWControlInfo(d.album,d.album.title),@"open":MWControlInfo(d.open,d.open.title),
        @"duration":MWRect([d.table rectOfColumn:4]),@"visible_rect":MWRect(d.table.visibleRect)};
    NSMutableData *data=[[NSJSONSerialization dataWithJSONObject:s options:0 error:NULL] mutableCopy];
    [data appendBytes:"" length:1]; d.buffer=data; return d.buffer.bytes;
}
int mw_discover_press(void *handle,const char *key,int index) {
    MWDiscovery *d=(__bridge MWDiscovery *)handle;
    NSString *action=MWText(key);
    if ([action isEqual:@"output"] && !d.footer.hidden && index>=0 && index<d.radios.count && d.radios[index].enabled) {
        [d.radios[index] performClick:nil]; return 1;
    }
    if (d.page.hidden) return 0;
    if ([action isEqual:@"select"] && index>=0 && index<d.rows.count) {
        [d.table selectRowIndexes:[NSIndexSet indexSetWithIndex:index] byExtendingSelection:NO]; return 1;
    }
    if ([action isEqual:@"copy"] && d.table.selectedRow>=0) { [d.table.menu performActionForItemAtIndex:2]; return 1; }
    return 0;
}
int mw_discover_radio_png(void *handle, int scale, const char *path) {
    MWDiscovery *d = (__bridge MWDiscovery *)handle;
    if (d.footer.hidden || (scale != 1 && scale != 2) || !path) return 0;
    NSButton *radio = d.radios.firstObject;
    NSView *root = d.chrome.window.contentView;
    NSView *parent = radio.superview;
    NSRect bounds = radio.bounds, frame = radio.frame, full = root.bounds;
    if (!root || !parent || NSIsEmptyRect(bounds) || NSIsEmptyRect(full)) return 0;
    NSArray<NSView *> *siblings = parent.subviews;
    NSUInteger index = [siblings indexOfObjectIdenticalTo:radio];
    NSView *next = index != NSNotFound && index+1 < siblings.count ? siblings[index+1] : nil;
    NSBitmapImageRep *bitmap = [root bitmapImageRepForCachingDisplayInRect:full];
    if (!bitmap || bitmap.pixelsWide < 1 || bitmap.pixelsHigh < 1) return 0;
    CGFloat sx = bitmap.pixelsWide / NSWidth(full), sy = bitmap.pixelsHigh / NSHeight(full);
    // Aqua radio buttons on macOS 27 can produce an entirely transparent PDF.
    // Re-render this same button, still attached to its real window, at the requested
    // pixels-per-point ratio. Crop the composited bitmap without scaling any source pixels.
    NSInteger width = lround(NSWidth(bounds)) * scale, height = lround(NSHeight(bounds)) * scale;
    NSRect destination = NSMakeRect(NSMinX(full)+round(32*sx)/sx, NSMinY(full)+round(64*sy)/sy,
                                    width/sx, height/sy);
    MWDiscoverySurface *probe = [[MWDiscoverySurface alloc] initWithFrame:destination];
    [root addSubview:probe positioned:NSWindowAbove relativeTo:nil];
    CGFloat oldContentsScale = radio.layer.contentsScale;
    @try {
        probe.bounds = NSMakeRect(0,0,NSWidth(bounds),NSHeight(bounds));
        [radio removeFromSuperview];
        [probe addSubview:radio];
        radio.frame = probe.bounds;
        if (radio.layer) radio.layer.contentsScale = scale;
        radio.needsDisplay = YES;
        [root layoutSubtreeIfNeeded];
        [d.chrome.window displayIfNeeded];
        [root cacheDisplayInRect:full toBitmapImageRep:bitmap];
        CGFloat top = root.isFlipped ? NSMinY(destination)-NSMinY(full) : NSMaxY(full)-NSMaxY(destination);
        CGRect rect = CGRectMake(round((NSMinX(destination)-NSMinX(full))*sx), round(top*sy), width, height);
        CGImageRef cropped = CGImageCreateWithImageInRect(bitmap.CGImage,rect);
        if (!cropped) return 0;
        NSBitmapImageRep *image = [[NSBitmapImageRep alloc] initWithCGImage:cropped];
        CGImageRelease(cropped);
        NSData *png = [image representationUsingType:NSBitmapImageFileTypePNG properties:@{}];
        return [png writeToFile:MWText(path) atomically:YES];
    } @finally {
        [radio removeFromSuperview];
        [parent addSubview:radio positioned:next ? NSWindowBelow : NSWindowAbove relativeTo:next];
        radio.frame = frame;
        radio.bounds = bounds;
        if (radio.layer && oldContentsScale > 0) radio.layer.contentsScale = oldContentsScale;
        [probe removeFromSuperview];
        [parent setNeedsDisplay:YES];
    }
}
void mw_discover_detach(void *handle) {
    MWDiscovery *d=CFBridgingRelease(handle); d.applying=YES;
    d.table.delegate=nil; d.table.dataSource=nil; [d.progress stopAnimation:nil];
    [d.footer removeFromSuperview]; [d.page removeFromSuperview];
}
