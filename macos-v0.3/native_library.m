// AppKit content for the local library. The Python controller owns the filesystem and playback.
#import <sys/stat.h>

// Use the bundled bridge even on the older Tk layout. Do the last identity
// check in the same process as the move. Never fall back to permanent deletion.
int mw_library_trash(const char *path, int64_t device, uint64_t inode, int64_t size,
                     int64_t modified, int64_t changed, char *detail, size_t capacity) {
    @autoreleasepool {
        NSFileManager *manager = NSFileManager.defaultManager;
        NSURL *url = [NSURL fileURLWithFileSystemRepresentation:path isDirectory:NO relativeToURL:nil];
        struct stat current;
        if (!url || lstat(path, &current) || !S_ISREG(current.st_mode) ||
            current.st_dev != device || current.st_ino != inode || current.st_size != size ||
            current.st_mtimespec.tv_sec * 1000000000LL + current.st_mtimespec.tv_nsec != modified ||
            current.st_ctimespec.tv_sec * 1000000000LL + current.st_ctimespec.tv_nsec != changed) {
            return 0;
        }
        NSError *error = nil;
        NSURL *trashed = nil;
        if (![manager trashItemAtURL:url resultingItemURL:&trashed error:&error]) {
            snprintf(detail, capacity, "%s", error.localizedDescription.UTF8String ?: "");
            return -1;
        }
        snprintf(detail, capacity, "%s", trashed.fileSystemRepresentation ?: "");
        return 1;
    }
}

@class MWLibraryHost;
@interface MWLibraryPane : NSView
@property (weak) MWLibraryHost *host;
@end
@interface MWAlbumGrid : NSCollectionView
@property (weak) MWLibraryHost *host;
@end
@interface MWLibraryTable : NSTableView
@property (weak) MWLibraryHost *host;
@end
@interface MWAlbumItem : NSCollectionViewItem
@property (strong) NSTextField *artist, *detail;
@end
@implementation MWAlbumItem
- (void)loadView {
    self.view = [[NSView alloc] initWithFrame:NSMakeRect(0,0,148,192)];
    self.view.wantsLayer = YES;
    self.view.layer.cornerRadius = 8;
    NSImageView *art = [[NSImageView alloc] initWithFrame:NSMakeRect(6,61,126,126)];
    [self.view addSubview:art];
    self.imageView = art;
    self.imageView.imageScaling = NSImageScaleProportionallyUpOrDown;
    self.imageView.wantsLayer = YES;
    self.imageView.layer.cornerRadius = 6;
    self.imageView.layer.masksToBounds = YES;
    NSTextField *name = MWLabel(@"", 13, NSFontWeightSemibold, NSColor.labelColor);
    [self.view addSubview:name];
    self.textField = name;
    self.artist = MWLabel(@"", 12, NSFontWeightRegular, NSColor.secondaryLabelColor);
    self.detail = MWLabel(@"", 11, NSFontWeightRegular, NSColor.secondaryLabelColor);
    for (NSView *child in @[self.artist,self.detail]) [self.view addSubview:child];
    self.textField.frame = NSMakeRect(6,41,136,18);
    self.artist.frame = NSMakeRect(6,23,136,17);
    self.detail.frame = NSMakeRect(6,5,136,17);
    for (NSTextField *label in @[self.textField,self.artist,self.detail]) {
        label.lineBreakMode = NSLineBreakByTruncatingTail;
        label.maximumNumberOfLines = 1;
    }
}
- (void)setSelected:(BOOL)value {
    [super setSelected:value];
    self.view.layer.backgroundColor = value ? [NSColor.selectedContentBackgroundColor colorWithAlphaComponent:.29].CGColor : NULL;
}
@end

@interface MWLibraryHost : NSObject <NSCollectionViewDataSource, NSCollectionViewDelegate, NSTableViewDataSource, NSTableViewDelegate, NSSearchFieldDelegate>
@property (weak) MWChrome *chrome;
@property (strong) MWLibraryPane *pane;
@property (strong) NSImageView *icon;
@property (strong) NSTextField *heading, *note, *now, *empty;
@property (strong) NSSegmentedControl *segments;
@property (strong) NSSearchField *query;
@property (strong) NSPopUpButton *artists, *formats;
@property (strong) NSMutableDictionary<NSString *,NSButton *> *buttons;
@property (strong) MWLibraryTable *table;
@property (strong) MWAlbumGrid *grid;
@property (strong) NSScrollView *gridScroll, *tableScroll;
@property (copy) NSArray<NSDictionary *> *albums, *tracks;
@property (strong) NSCache<NSString *,NSImage *> *covers;
@property (strong) NSMutableSet<NSString *> *requested;
@property BOOL gridMode, applying;
@property NSInteger generation;
@property (strong) NSData *snapshotData;
- (void)layout;
- (void)emit:(NSString *)action value:(NSString *)value row:(NSInteger)row;
- (NSMenu *)menuForRow:(NSInteger)row;
- (void)apply:(NSDictionary *)state;
@end
@implementation MWLibraryPane
- (BOOL)isFlipped { return YES; }
- (void)layout { [super layout]; [self.host layout]; }
- (void)drawRect:(NSRect)dirty { [NSColor.windowBackgroundColor setFill]; NSRectFill(NSIntersectionRect(dirty,self.bounds)); }
@end
@implementation MWAlbumGrid
- (NSMenu *)menuForEvent:(NSEvent *)event {
    NSIndexPath *ip = [self indexPathForItemAtPoint:[self convertPoint:event.locationInWindow fromView:nil]];
    if (!ip) return nil;
    self.selectionIndexPaths = [NSSet setWithObject:ip];
    return [self.host menuForRow:ip.item];
}
- (void)mouseDown:(NSEvent *)event {
    if (event.modifierFlags & NSEventModifierFlagControl) { [super mouseDown:event]; return; }
    NSIndexPath *ip = [self indexPathForItemAtPoint:[self convertPoint:event.locationInWindow fromView:nil]];
    [super mouseDown:event];
    if (ip && event.clickCount == 2) [self.host emit:@"openAlbum" value:nil row:ip.item];
}
- (void)keyDown:(NSEvent *)event {
    NSIndexPath *ip = self.selectionIndexPaths.anyObject;
    if (ip && (event.keyCode == 36 || event.keyCode == 76)) [self.host emit:@"openAlbum" value:nil row:ip.item];
    else [super keyDown:event];
}
@end
@implementation MWLibraryTable
- (NSMenu *)menuForEvent:(NSEvent *)event {
    NSInteger row = [self rowAtPoint:[self convertPoint:event.locationInWindow fromView:nil]];
    if (row < 0) return nil;
    if (![self.selectedRowIndexes containsIndex:row]) [self selectRowIndexes:[NSIndexSet indexSetWithIndex:row] byExtendingSelection:NO];
    return [self.host menuForRow:row];
}
- (void)keyDown:(NSEvent *)event {
    if (self.selectedRow >= 0 && (event.keyCode == 36 || event.keyCode == 76)) [self.host emit:@"preview" value:nil row:self.selectedRow];
    else [super keyDown:event];
}
@end

@implementation MWLibraryHost
- (instancetype)initWithChrome:(MWChrome *)chrome {
    if (!(self = [super init])) return nil;
    _chrome = chrome; _generation = -1; _gridMode = YES;
    _albums = @[]; _tracks = @[];
    _buttons = [NSMutableDictionary dictionary]; _covers = [NSCache new]; _requested = [NSMutableSet set];
    _covers.countLimit = 160;
    _covers.totalCostLimit = 32 * 1024 * 1024;
    _pane = [MWLibraryPane new]; _pane.host = self; _pane.hidden = YES; _pane.clipsToBounds = YES;
    _icon = [NSImageView imageViewWithImage:[NSImage imageWithSystemSymbolName:@"music.note.list" accessibilityDescription:nil]];
    _icon.contentTintColor = NSColor.controlAccentColor;
    _heading = MWLabel(@"我的音乐库",24,NSFontWeightBold,NSColor.labelColor);
    _note = MWLabel(@"",12,NSFontWeightRegular,NSColor.secondaryLabelColor);
    _now = MWLabel(@"",13,NSFontWeightRegular,NSColor.labelColor);
    _empty = MWLabel(@"曲库中没有符合条件的音乐",13,NSFontWeightRegular,NSColor.secondaryLabelColor);
    _empty.alignment = NSTextAlignmentCenter;
    _segments = [NSSegmentedControl segmentedControlWithLabels:@[@"专辑网格",@"曲目列表"] trackingMode:NSSegmentSwitchTrackingSelectOne target:self action:@selector(control:)];
    _segments.segmentStyle = NSSegmentStyleAutomatic; _segments.identifier = @"view";
    _query = [[NSSearchField alloc] initWithFrame:NSZeroRect]; _query.placeholderString = @"搜索曲名、艺人或专辑";
    _query.delegate = self; [_query setAccessibilityLabel:@"搜索音乐库"]; _query.sendsSearchStringImmediately = YES;
    _artists = [[NSPopUpButton alloc] initWithFrame:NSZeroRect pullsDown:NO]; _artists.identifier = @"artist";
    _formats = [[NSPopUpButton alloc] initWithFrame:NSZeroRect pullsDown:NO]; _formats.identifier = @"fmt";
    for (NSPopUpButton *popup in @[_artists,_formats]) { popup.target = self; popup.action = @selector(control:); }
    [_artists setAccessibilityLabel:@"筛选艺人"]; [_formats setAccessibilityLabel:@"筛选格式"];
    for (NSArray *spec in @[@[@"reveal",@"打开所在文件夹",@"folder"],@[@"refresh",@"刷新曲库",@"arrow.clockwise"],
                            @[@"back",@"所有专辑",@"chevron.backward"],@[@"pause",@"播放",@"play.fill"],@[@"stop",@"停止",@"stop.fill"]]) {
        NSButton *b = [NSButton buttonWithTitle:spec[1] target:self action:@selector(control:)];
        b.identifier = spec[0]; b.bezelStyle = NSBezelStyleRounded;
        b.image = [NSImage imageWithSystemSymbolName:spec[2] accessibilityDescription:nil];
        b.imagePosition = NSImageLeading; b.imageScaling = NSImageScaleProportionallyDown;
        [_pane addSubview:b]; _buttons[spec[0]] = b;
    }
    NSCollectionViewFlowLayout *flow = [NSCollectionViewFlowLayout new];
    flow.itemSize = NSMakeSize(148,192); flow.minimumInteritemSpacing = 10; flow.minimumLineSpacing = 12;
    flow.sectionInset = NSEdgeInsetsMake(8,8,8,8);
    _grid = [[MWAlbumGrid alloc] initWithFrame:NSMakeRect(0,0,480,200)];
    _grid.host = self; _grid.collectionViewLayout = flow; _grid.selectable = YES; _grid.allowsMultipleSelection = NO;
    _grid.dataSource = self; _grid.delegate = self; _grid.backgroundColors = @[NSColor.controlBackgroundColor];
    [_grid registerClass:MWAlbumItem.class forItemWithIdentifier:@"album"];
    [_grid setAccessibilityLabel:@"专辑网格"];
    _table = [[MWLibraryTable alloc] initWithFrame:NSZeroRect]; _table.host = self;
    _table.style = NSTableViewStyleInset; _table.usesAlternatingRowBackgroundColors = YES;
    _table.allowsMultipleSelection = YES; _table.rowHeight = 29; _table.target = self;
    _table.doubleAction = @selector(doubleTrack:); _table.delegate = self; _table.dataSource = self;
    _table.columnAutoresizingStyle = NSTableViewUniformColumnAutoresizingStyle;
    for (NSArray *col in @[@[@"title",@"曲目",@175],@[@"artist",@"艺人",@105],@[@"album",@"专辑",@130],
                           @[@"quality",@"音质规格",@110],@[@"duration",@"时长",@52]]) {
        NSTableColumn *c = [[NSTableColumn alloc] initWithIdentifier:col[0]]; c.title = col[1];
        c.minWidth = [col[0] isEqualToString:@"duration"] ? 42 : 58; c.width = [col[2] doubleValue];
        [_table addTableColumn:c];
    }
    [_table setAccessibilityLabel:@"音乐库曲目列表"];
    _gridScroll = [NSScrollView new]; _tableScroll = [NSScrollView new];
    for (NSScrollView *scroll in @[_gridScroll,_tableScroll]) {
        scroll.hasVerticalScroller = YES; scroll.autohidesScrollers = YES; scroll.borderType = NSNoBorder;
    }
    _tableScroll.hasHorizontalScroller = YES;
    _gridScroll.documentView = _grid; _tableScroll.documentView = _table;
    for (NSView *v in @[_icon,_heading,_segments,_query,_artists,_formats,_note,_now,_gridScroll,_tableScroll,_empty]) [_pane addSubview:v];
    [chrome.window.contentView addSubview:_pane positioned:NSWindowAbove relativeTo:nil];
    return self;
}
- (void)layout {
    CGFloat width = NSWidth(self.pane.bounds), height = NSHeight(self.pane.bounds), right = width-4;
    if (width <= 0 || height <= 0) return;
    self.icon.frame = NSMakeRect(4,6,26,28);
    self.heading.frame = NSMakeRect(36,2,155,34);
    for (NSString *key in @[@"refresh",@"reveal"]) {
        NSButton *b = self.buttons[key]; CGFloat w = ceil(b.fittingSize.width) + 4;
        b.frame = NSMakeRect(right-w,5,w,28); right -= w + 4;
    }
    CGFloat sw = ceil(self.segments.fittingSize.width) + 6;
    self.segments.frame = NSMakeRect(right-sw,6,sw,25);
    CGFloat filterWidth = MIN(150, MAX(94, width*.19));
    self.formats.frame = NSMakeRect(width-filterWidth,44,filterWidth,26);
    self.artists.frame = NSMakeRect(width-2*filterWidth-7,44,filterWidth,26);
    self.query.frame = NSMakeRect(2,44,MAX(30,width-2*filterWidth-17),26);
    self.note.frame = NSMakeRect(4,80,MAX(20,width-110),20);
    self.buttons[@"back"].frame = NSMakeRect(width-96,76,94,26);
    NSRect body = NSMakeRect(0,106,width,MAX(1,height-146));
    self.gridScroll.frame = body; self.tableScroll.frame = body;
    self.empty.frame = NSMakeRect(0,NSMidY(body)-10,width,24);
    self.now.frame = NSMakeRect(5,height-28,MAX(36,width-200),22);
    self.buttons[@"stop"].frame = NSMakeRect(width-84,height-32,82,30);
    self.buttons[@"pause"].frame = NSMakeRect(width-174,height-32,86,30);
}
- (NSInteger)numberOfSectionsInCollectionView:(NSCollectionView *)grid { return 1; }
- (NSInteger)collectionView:(NSCollectionView *)grid numberOfItemsInSection:(NSInteger)section { return self.albums.count; }
- (NSCollectionViewItem *)collectionView:(NSCollectionView *)grid itemForRepresentedObjectAtIndexPath:(NSIndexPath *)ip {
    MWAlbumItem *item = (MWAlbumItem *)[grid makeItemWithIdentifier:@"album" forIndexPath:ip];
    NSDictionary *row = self.albums[ip.item]; NSString *key = row[@"id"];
    item.representedObject = row; item.textField.stringValue = row[@"title"]; item.artist.stringValue = row[@"artist"];
    item.detail.stringValue = row[@"detail"]; item.view.toolTip = row[@"title"];
    NSImage *cover = [self.covers objectForKey:key];
    item.imageView.image = cover ?: [NSImage imageWithSystemSymbolName:@"square.stack.fill" accessibilityDescription:@"无封面"];
    item.imageView.contentTintColor = cover ? nil : NSColor.tertiaryLabelColor;
    [item.view setAccessibilityLabel:[NSString stringWithFormat:@"%@，%@，%@",row[@"title"],row[@"artist"],row[@"detail"]]];
    if (!cover && ![self.requested containsObject:key] && !self.pane.hidden) {
        [self.requested addObject:key]; [self emit:@"cover" value:key row:-1];
    }
    return item;
}
- (NSInteger)numberOfRowsInTableView:(NSTableView *)table { return self.tracks.count; }
- (NSView *)tableView:(NSTableView *)table viewForTableColumn:(NSTableColumn *)col row:(NSInteger)row {
    NSTextField *cell = [table makeViewWithIdentifier:col.identifier owner:self];
    if (!cell) { cell = MWLabel(@"",13,NSFontWeightRegular,NSColor.labelColor); cell.identifier = col.identifier; }
    cell.stringValue = self.tracks[row][col.identifier]; cell.lineBreakMode = NSLineBreakByTruncatingTail;
    cell.toolTip = cell.stringValue;
    if ([col.identifier isEqualToString:@"duration"]) cell.alignment = NSTextAlignmentRight;
    return cell;
}
- (void)tableViewSelectionDidChange:(NSNotification *)note { if (!self.applying) [self emit:@"selection" value:nil row:self.table.selectedRow]; }
- (void)collectionView:(NSCollectionView *)view didSelectItemsAtIndexPaths:(NSSet<NSIndexPath *> *)paths {
    NSIndexPath *ip = paths.anyObject; if (ip && !self.applying) [self emit:@"selection" value:nil row:ip.item];
}
- (void)doubleTrack:(NSTableView *)table { if (table.clickedRow >= 0) [self emit:@"preview" value:nil row:table.clickedRow]; }
- (void)controlTextDidChange:(NSNotification *)note {
    if (note.object == self.query && ![(NSTextView *)self.query.currentEditor hasMarkedText]) [self emit:@"query" value:self.query.stringValue row:-1];
}
- (void)control:(NSControl *)sender {
    NSString *key = sender.identifier;
    if (sender == self.segments) key = self.segments.selectedSegment == 0 ? @"albums" : @"tracks";
    NSString *value = [sender isKindOfClass:NSPopUpButton.class] ? ((NSPopUpButton *)sender).titleOfSelectedItem : nil;
    NSInteger row = self.gridMode ? (self.grid.selectionIndexPaths.anyObject ? (NSInteger)self.grid.selectionIndexPaths.anyObject.item : -1) : self.table.selectedRow;
    [self emit:key value:value row:row];
}
- (void)emit:(NSString *)action value:(NSString *)value row:(NSInteger)row {
    if (self.pane.hidden || self.chrome.window.attachedSheet || ![self.chrome.selected isEqualToString:@"library"]) return;
    NSArray *items = self.gridMode ? self.albums : self.tracks;
    NSMutableDictionary *event = [@{@"action":action,@"value":value ?: @"",@"id":row>=0 && row<(NSInteger)items.count ? items[row][@"id"] : @""} mutableCopy];
    if (!self.gridMode) {
        NSMutableArray *ids = [NSMutableArray array];
        [self.table.selectedRowIndexes enumerateIndexesUsingBlock:^(NSUInteger n, BOOL *stop) {
            if (n < items.count) [ids addObject:items[n][@"id"]];
        }];
        event[@"selected"] = ids;
    }
    NSData *json = [NSJSONSerialization dataWithJSONObject:event options:0 error:NULL];
    [self.chrome emit:[@"libraryEvent:" stringByAppendingString:[[NSString alloc] initWithData:json encoding:NSUTF8StringEncoding]]];
}
- (NSMenu *)menuForRow:(NSInteger)row {
    NSMenu *menu = [[NSMenu alloc] initWithTitle:@""];
    NSArray *items = self.gridMode ? @[@[@"openAlbum",@"打开专辑"],@[@"reveal",@"打开专辑目录"],@[@"copyFolder",@"复制专辑文件夹路径"],@[@"copyPath",@"复制完整文件路径"],@[@"tags",@"在「标签与歌词」中批量编辑整专"],@[@"convert",@"发送到「本地转码」"],@[@"navidrome",@"发送到 Navidrome…"]] :
        @[@[@"preview",@"播放 / 暂停试听"],@[@"reveal",@"打开所在文件夹（定位文件）"],@[@"tags",@"在「标签与歌词」中编辑"],@[@"convert",@"发送到「本地转码」"],@[@"navidrome",@"发送到 Navidrome…"],@[@"copyPath",@"复制完整文件路径"],@[@"copyFolder",@"复制所在文件夹路径"],@[@"copyName",@"复制歌名与艺人"],@[@"delete",@"删除本地文件…"]];
    for (NSArray *entry in items) {
        NSMenuItem *item = [menu addItemWithTitle:entry[1] action:@selector(menuClick:) keyEquivalent:@""];
        item.target = self; item.representedObject = entry[0]; item.tag = row;
    }
    return menu;
}
- (void)menuClick:(NSMenuItem *)item { [self emit:item.representedObject value:nil row:item.tag]; }
- (void)apply:(NSDictionary *)s {
    self.applying = YES;
    self.note.stringValue = s[@"note"]; self.now.stringValue = s[@"now"];
    self.buttons[@"pause"].title = s[@"playTitle"]; self.buttons[@"pause"].enabled = [s[@"canPause"] boolValue];
    self.buttons[@"pause"].image = [NSImage imageWithSystemSymbolName:[s[@"playTitle"] isEqualToString:@"暂停"] ? @"pause.fill" : @"play.fill" accessibilityDescription:nil];
    self.buttons[@"stop"].enabled = [s[@"canStop"] boolValue];
    if (s[@"grid"]) {
        self.gridMode = [s[@"grid"] boolValue]; self.segments.selectedSegment = self.gridMode ? 0 : 1;
        self.gridScroll.hidden = !self.gridMode; self.tableScroll.hidden = self.gridMode;
        self.buttons[@"back"].hidden = ![s[@"detail"] boolValue];
        if (![self.query.stringValue isEqualToString:s[@"query"]] && ![(NSTextView *)self.query.currentEditor hasMarkedText]) self.query.stringValue = s[@"query"];
        for (NSArray *spec in @[@[self.artists,s[@"artists"],s[@"artist"]],@[self.formats,s[@"formats"],s[@"fmt"]]]) {
            NSPopUpButton *menu = spec[0]; if (![menu.itemTitles isEqual:spec[1]]) { [menu removeAllItems]; [menu addItemsWithTitles:spec[1]]; }
            [menu selectItemWithTitle:spec[2]];
        }
        BOOL rescan = self.generation != [s[@"generation"] integerValue]; self.generation = [s[@"generation"] integerValue];
        if (rescan) { [self.covers removeAllObjects]; [self.requested removeAllObjects]; }
        if (rescan || ![self.albums isEqual:s[@"albums"]]) {
            self.albums = s[@"albums"]; [self.grid reloadData];
        }
        if (![self.tracks isEqual:s[@"tracks"]]) {
            self.tracks = s[@"tracks"];
            self.table.usesAlternatingRowBackgroundColors = self.tracks.count != 0;
            [self.table reloadData];
        }
        if (self.gridMode && s[@"selectedAlbum"]) {
            NSUInteger index = [self.albums indexOfObjectPassingTest:^BOOL(NSDictionary *album, NSUInteger i, BOOL *stop) {
                return [album[@"id"] isEqual:s[@"selectedAlbum"]];
            }];
            NSSet *chosen = index == NSNotFound ? [NSSet set] : [NSSet setWithObject:[NSIndexPath indexPathForItem:index inSection:0]];
            if (![chosen isEqual:self.grid.selectionIndexPaths]) self.grid.selectionIndexPaths = chosen;
        }
        self.empty.hidden = (self.gridMode ? self.albums.count : self.tracks.count) > 0;
    }
    if (s[@"selected"]) {
        NSSet *wanted = [NSSet setWithArray:s[@"selected"]];
        NSIndexSet *rows = [self.tracks indexesOfObjectsPassingTest:^BOOL(NSDictionary *track, NSUInteger i, BOOL *stop) {
            return [wanted containsObject:track[@"id"]];
        }];
        if (![rows isEqual:self.table.selectedRowIndexes]) [self.table selectRowIndexes:rows byExtendingSelection:NO];
    }
    self.applying = NO; self.pane.needsLayout = YES;
}
@end

void *mw_library_attach(void *handle) {
    if (!handle || !NSThread.isMainThread) return NULL;
    MWChrome *chrome = (__bridge MWChrome *)handle;
    return chrome.window.contentView ? (__bridge_retained void *)[[MWLibraryHost alloc] initWithChrome:chrome] : NULL;
}
void mw_library_layout(void *handle, double x, double y, double w, double h, double rw, double rh) {
    MWLibraryHost *host = (__bridge MWLibraryHost *)handle;
    BOOL shown = w>0 && h>0 && rw>0 && rh>0 && [host.chrome.selected isEqualToString:@"library"];
    if (!shown && host.query.currentEditor) [host.chrome.window makeFirstResponder:host.chrome.window.contentView];
    host.pane.hidden = !shown;
    if (shown) { host.pane.frame = MWParentFrame(host.chrome.window.contentView,NSMakeRect(x,y,w,h),rw,rh); [host.pane layoutSubtreeIfNeeded]; }
}
void mw_library_state(void *handle,const char *text) {
    MWLibraryHost *host = (__bridge MWLibraryHost *)handle; NSDictionary *state = MWTableJSON(text);
    if (state && host) [host apply:state];
}
void mw_library_image(void *handle,const char *key,const char *bytes,size_t size) {
    MWLibraryHost *h = (__bridge MWLibraryHost *)handle;
    NSString *path = MWText(key);
    NSImage *image = [[NSImage alloc] initWithData:[NSData dataWithBytes:bytes length:size]];
    if (!image) return;
    [h.requested removeObject:path];
    [h.covers setObject:image forKey:path cost:(NSUInteger)(ceil(image.size.width) * ceil(image.size.height) * 4)];
    for (MWAlbumItem *item in h.grid.visibleItems) if ([item.representedObject[@"id"] isEqual:path]) {
        item.imageView.image = image; item.imageView.contentTintColor = nil;
    }
}
const char *mw_library_snapshot(void *handle) {
    MWLibraryHost *h = (__bridge MWLibraryHost *)handle;
    if (!h) return NULL;
    NSMutableArray *titles = [NSMutableArray array];
    for (NSDictionary *album in h.albums) [titles addObject:album[@"title"]];
    NSMutableArray *realCovers = [NSMutableArray array];
    NSMutableArray *coverPixels = [NSMutableArray array];
    for (MWAlbumItem *item in h.grid.visibleItems) {
        NSString *key = item.representedObject[@"id"];
        NSImage *image = [h.covers objectForKey:key];
        if (image && item.imageView.image == image) {
            [realCovers addObject:key];
            [coverPixels addObject:MWArtworkPixels(item.imageView.image)];
        }
    }
    NSDictionary *state = @{@"visible":@(!h.pane.hidden),@"grid":@(h.gridMode),@"gridClass":NSStringFromClass([h.grid superclass]),
        @"tableClass":NSStringFromClass([h.table superclass]),@"searchClass":NSStringFromClass(h.query.class),
        @"albums":titles,@"tracks":[h.tracks valueForKey:@"title"],@"covers":realCovers,@"cover_pixels":coverPixels,
        @"query":h.query.stringValue,@"artist":h.artists.titleOfSelectedItem ?: @"",
        @"fmt":h.formats.titleOfSelectedItem ?: @"",@"note":h.note.stringValue,@"menu":[[h menuForRow:0].itemArray valueForKey:@"title"]};
    h.snapshotData = MWLinksJSON(state); return h.snapshotData.bytes;
}
int mw_library_press(void *handle,const char *action,const char *arg) {
    MWLibraryHost *h = (__bridge MWLibraryHost *)handle;
    if (!h || h.pane.hidden) return 0;
    NSString *key = MWText(action), *value = MWText(arg);
    if ([key isEqual:@"query"]) { h.query.stringValue = value; [h controlTextDidChange:[NSNotification notificationWithName:NSControlTextDidChangeNotification object:h.query]]; }
    else if ([key isEqual:@"artist"] || [key isEqual:@"fmt"]) {
        NSPopUpButton *p = [key isEqual:@"artist"] ? h.artists : h.formats; if (![p itemWithTitle:value]) return 0;
        [p selectItemWithTitle:value]; [h control:p];
    } else if ([key isEqual:@"albums"] || [key isEqual:@"tracks"]) { h.segments.selectedSegment = [key isEqual:@"albums"] ? 0 : 1; [h control:h.segments]; }
    else if (h.buttons[key] && h.buttons[key].enabled) [h.buttons[key] performClick:nil];
    else {
        NSInteger row = [value integerValue]; NSArray *items = h.gridMode ? h.albums : h.tracks; if (row<0 || row>=(NSInteger)items.count) return 0;
        if (h.gridMode) h.grid.selectionIndexPaths = [NSSet setWithObject:[NSIndexPath indexPathForItem:row inSection:0]];
        else [h.table selectRowIndexes:[NSIndexSet indexSetWithIndex:row] byExtendingSelection:NO];
        NSMenu *menu = [h menuForRow:row];
        NSInteger i = [menu indexOfItemWithRepresentedObject:key]; if (i<0) return 0; [menu performActionForItemAtIndex:i];
    }
    return 1;
}
void mw_library_detach(void *handle) {
    if (!handle) return;
    MWLibraryHost *h = CFBridgingRelease(handle); h.query.delegate = nil; h.table.delegate = nil; h.table.dataSource = nil;
    h.grid.delegate = nil; h.grid.dataSource = nil; [h.pane removeFromSuperview];
}
