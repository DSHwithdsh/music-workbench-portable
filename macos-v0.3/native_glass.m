// AppKit companion for the Tk main window. Every entry point runs on Tk's UI thread.
#import <AppKit/AppKit.h>
#import <CoreGraphics/CoreGraphics.h>
#import <math.h>

#define MW_GLASS_HOST 1


static NSString *MWText(const char *s) {
    return s ? ([NSString stringWithUTF8String:s] ?: @"") : @"";
}

static NSArray *MWRect(NSRect r) {
    return @[@(r.origin.x), @(r.origin.y), @(r.size.width), @(r.size.height)];
}

// One type scale for the whole native shell. mac_theme.py mirrors these sizes
// so the AppKit chrome and the Tk content agree on 13pt body text.
typedef NS_ENUM(NSInteger, MWType) {
    MWTypeBrand = 0,   // 23 brand wordmark
    MWTypePageTitle,   // 27 page heading
    MWTypeHeadline,    // 23 album headline
    MWTypeArtist,      // 14 secondary headline
    MWTypeBody,        // 13 body text
    MWTypeBodySmall,   // 12 secondary body
    MWTypeCaption,     // 11 section captions
    MWTypeBadge,       // 12 service badge
    MWTypeNavIcon,     // 15 navigation symbols
    MWTypeControlIcon, // 13 control symbols
    MWTypeBrandIcon,   // 22 brand symbol
    MWTypeBadgeIcon,   // 14 badge symbol
    MWTypeHeadingIcon, // 21 page heading symbol
};
static const CGFloat MWTypeSizes[] = {23, 27, 23, 14, 13, 12, 11, 12, 15, 13, 22, 14, 21};

static CGFloat MWTypeSize(MWType type) {
    NSInteger count = (NSInteger)(sizeof(MWTypeSizes) / sizeof(MWTypeSizes[0]));
    return type >= 0 && type < count ? MWTypeSizes[type] : 13;
}

static NSFont *MWFont(MWType type, NSFontWeight weight) {
    return [NSFont systemFontOfSize:MWTypeSize(type) weight:weight];
}

// The system accessibility switches are read once per change instead of on
// every repaint. displayOptionsChanged: refreshes both caches.
static BOOL MWDisplayOptionsLoaded = NO;
static BOOL MWIncreaseContrastCached = NO;
static BOOL MWReduceMotionCached = NO;

static void MWReloadDisplayOptions(void) {
    NSWorkspace *workspace = NSWorkspace.sharedWorkspace;
    MWIncreaseContrastCached = workspace.accessibilityDisplayShouldIncreaseContrast;
    MWReduceMotionCached = workspace.accessibilityDisplayShouldReduceMotion;
    MWDisplayOptionsLoaded = YES;
}

static BOOL MWIncreaseContrast(void) {
    if (!MWDisplayOptionsLoaded) MWReloadDisplayOptions();
    return MWIncreaseContrastCached;
}

static BOOL MWReduceMotion(void) {
    if (!MWDisplayOptionsLoaded) MWReloadDisplayOptions();
    return MWReduceMotionCached;
}

static BOOL MWDarkAppearance(NSAppearance *appearance) {
    NSAppearanceName name = [appearance bestMatchFromAppearancesWithNames:
        @[NSAppearanceNameAqua, NSAppearanceNameDarkAqua]];
    return [name isEqualToString:NSAppearanceNameDarkAqua];
}

static BOOL MWDark(NSWindow *window) {
    return window && MWDarkAppearance(window.effectiveAppearance);
}

// Views own an effective appearance before they reach a window, and it stays
// correct while the window changes appearance underneath them.
static BOOL MWDarkView(NSView *view) {
    return view && MWDarkAppearance(view.effectiveAppearance);
}

// Cross-fade helpers. NSAnimationContext runs on the run loop, so Tk's timer
// callbacks keep firing while a transition plays.
static void MWFadeIn(NSView *view, CGFloat duration) {
    if (MWReduceMotion()) { view.alphaValue = 1; return; }
    view.alphaValue = 0;
    [NSAnimationContext runAnimationGroup:^(NSAnimationContext *context) {
        context.duration = duration;
        view.animator.alphaValue = 1;
    } completionHandler:nil];
}

static void MWSetVisible(NSView *view, BOOL visible) {
    if (view.hidden != visible) return;
    if (!visible) { view.hidden = YES; view.alphaValue = 1; return; }
    view.hidden = NO;
    MWFadeIn(view, 0.14);
}

@interface MWFlipped : NSView
@end
@implementation MWFlipped
- (BOOL)isFlipped { return YES; }
@end

@interface MWServiceBadge : MWFlipped
@property (copy) NSString *state;
@property (copy) NSString *symbol;
@property (strong) NSImageView *icon;
@property (strong) NSTextField *label;
@property (strong) NSColor *fill;
- (void)updateState:(NSString *)state message:(NSString *)message;
- (void)refreshColors;
@end

@interface MWNavCell : NSButtonCell
@end
@implementation MWNavCell
- (void)drawInteriorWithFrame:(NSRect)r inView:(NSView *)view {
    [super drawInteriorWithFrame:NSInsetRect(r, 9, 0) inView:view];
}
@end

@interface MWNavButton : NSButton
@property (copy) NSString *key;
@property (copy) NSString *symbol;
@property BOOL chosen;
@property BOOL hovered;
@property (strong) NSTrackingArea *rowTracking;
@end
@implementation MWNavButton
+ (Class)cellClass { return MWNavCell.class; }
- (BOOL)isAccessibilitySelected { return self.chosen; }
- (void)updateTrackingAreas {
    [super updateTrackingAreas];
    if (self.rowTracking) [self removeTrackingArea:self.rowTracking];
    self.rowTracking = [[NSTrackingArea alloc] initWithRect:NSZeroRect options:
        NSTrackingInVisibleRect | NSTrackingMouseEnteredAndExited | NSTrackingActiveInKeyWindow
        owner:self userInfo:nil];
    [self addTrackingArea:self.rowTracking];
}
- (void)mouseEntered:(NSEvent *)event { self.hovered = YES; self.needsDisplay = YES; }
- (void)mouseExited:(NSEvent *)event { self.hovered = NO; self.needsDisplay = YES; }
- (void)drawRect:(NSRect)dirty {
    BOOL contrast = MWIncreaseContrast();
    if (self.chosen || (self.hovered && self.enabled) || self.highlighted) {
        NSBezierPath *pill = [NSBezierPath bezierPathWithRoundedRect:NSInsetRect(self.bounds, 1, 1)
                                                              xRadius:9 yRadius:9];
        NSColor *color = self.chosen ? NSColor.systemPinkColor : NSColor.labelColor;
        [[color colorWithAlphaComponent:self.chosen ? 0.16 : 0.08] setFill];
        [pill fill];
        if (contrast && self.chosen) {
            [NSColor.labelColor setStroke];
            [pill stroke];
        }
    }
    [super drawRect:dirty];
}
@end

@class MWChrome;
@interface MWSearchField : NSSearchField
@property (weak) MWChrome *owner;
@end

@interface MWChrome : NSObject <NSSearchFieldDelegate>
@property (weak) NSWindow *window;
@property (strong) NSMutableArray<NSString *> *events;
@property (strong) NSData *eventBuffer;
@property (strong) NSView *sidebarGlass;
@property (strong) NSView *searchGlass;
@property (strong) MWFlipped *sidebar;
@property (strong) MWFlipped *bar;
@property (strong) NSMutableDictionary<NSString *, MWNavButton *> *buttons;
@property (strong) NSTextField *brand;
@property (strong) NSImageView *brandMark;
@property (strong) NSArray<NSTextField *> *headings;
@property (strong) MWServiceBadge *serviceBadge;
@property (strong) NSBox *separator;
@property (strong) MWSearchField *query;
@property (strong) NSPopUpButton *kind;
@property (strong) NSPopUpButton *country;
@property (strong) NSButton *submit;
@property (strong) NSArray<MWFlipped *> *queueGroups;
@property (strong) NSMutableArray<NSValue *> *queueSlots;
@property (strong) NSMutableDictionary<NSString *, NSButton *> *queueButtons;
@property (strong) NSSegmentedControl *queueSegments;
@property (weak) NSScrollView *taskTableScroll;
@property (weak) NSScrollView *linksScroll;
@property BOOL queueLogExpanded, queueLogPaused;
@property (strong) NSArray<NSScrollView *> *queueLogs;
@property (copy) NSString *selected;
@property (copy) NSArray<NSString *> *countryChoices;
@property (strong) NSData *jsonBuffer;
@property (strong) NSData *valueBuffer;
@property (strong) id contentClickMonitor;
@property NSRect sidebarSlot;
@property NSRect searchSlot;
- (instancetype)initWithWindow:(NSWindow *)window;
- (NSPopUpButton *)makePopup:(NSString *)label;
- (void)emit:(NSString *)key;
- (void)layoutSidebar;
- (void)layoutSearch;
- (void)installQueueControls;
- (void)layoutQueueGroup:(NSInteger)group;
@end

@implementation MWSearchField
- (void)mouseDown:(NSEvent *)event {
    if (!self.currentEditor) [self.owner emit:@"searchEditing"];
    [super mouseDown:event];
}
@end

static NSTextField *MWLabel(NSString *title, CGFloat size, NSFontWeight weight, NSColor *color) {
    NSTextField *field = [NSTextField labelWithString:title];
    field.font = [NSFont systemFontOfSize:size weight:weight];
    field.textColor = color;
    field.lineBreakMode = NSLineBreakByTruncatingTail;
    // A truncated single line stays reachable: the full text is one hover away.
    field.toolTip = title.length ? title : nil;
    return field;
}

static NSImage *MWSymbol(NSString *symbol, CGFloat size, NSFontWeight weight) {
    NSImage *image = [NSImage imageWithSystemSymbolName:symbol accessibilityDescription:nil];
    return [image imageWithSymbolConfiguration:
        [NSImageSymbolConfiguration configurationWithPointSize:size weight:weight]];
}

static NSColor *MWColor(unsigned rgb) {
    return [NSColor colorWithSRGBRed:((rgb >> 16) & 255) / 255.0 green:((rgb >> 8) & 255) / 255.0
                                blue:(rgb & 255) / 255.0 alpha:1];
}

// The order of the seven actions is the enabled-mask contract with the Tk bridge.
static NSArray<NSArray<NSString *> *> *MWQueueItems(void) {
    static NSArray *items;
    static dispatch_once_t once;
    dispatch_once(&once, ^{
        items = @[@[@"queueStart", @"开始下载并处理", @"开始下载", @"arrow.down.circle.fill"],
                  @[@"queueRetry", @"仅重试失败项", @"重试失败项", @"arrow.clockwise"],
                  @[@"queueMatch", @"本次成品自动匹配", @"匹配成品", @"tag"],
                  @[@"queueReveal", @"打开所在文件夹", @"所在文件夹", @"folder"],
                  @[@"queueReports", @"查看日志和报告", @"日志和报告", @"doc.text"],
                  @[@"queueLog", @"展开服务日志", @"服务日志", @"chevron.right"],
                  @[@"queueCode", @"发送验证码", @"发送验证码", @"key"],
                  @[@"queueScroll", @"暂停自动滚动", @"暂停滚动", @"pause"],
                  @[@"queueCopy", @"复制任务日志", @"复制日志", @"doc.on.doc"]];
    });
    return items;
}

static NSArray<NSString *> *MWSectionSymbols(void) { return @[@"list.bullet", @"music.note.list"]; }

@implementation MWServiceBadge
- (instancetype)initWithFrame:(NSRect)rect {
    self = [super initWithFrame:rect];
    if (!self) return nil;
    self.icon = [NSImageView new];
    self.label = MWLabel(@"", MWTypeSize(MWTypeBadge), NSFontWeightSemibold, NSColor.labelColor);
    [self.icon setAccessibilityElement:NO];
    [self.label setAccessibilityElement:NO];
    [self addSubview:self.icon];
    [self addSubview:self.label];
    [self setAccessibilityElement:YES];
    [self setAccessibilityRole:NSAccessibilityStaticTextRole];
    [self setAccessibilityLabel:@"解密服务状态"];
    [self updateState:@"unknown" message:@""];
    return self;
}
- (void)updateState:(NSString *)state message:(NSString *)message {
    if (![self.state isEqualToString:state]) {
        self.state = state;
        self.symbol = @{@"ready":@"checkmark.circle.fill", @"partial":@"exclamationmark.triangle.fill",
                        @"offline":@"stop.circle", @"unknown":@"questionmark.circle"}[state] ?: @"questionmark.circle";
        self.icon.image = MWSymbol(self.symbol, MWTypeSize(MWTypeBadgeIcon), NSFontWeightSemibold);
    }
    // The first state arrives before the view reaches a window, and the Tk
    // bridge keeps sending "unknown" afterwards. Repaint unconditionally so a
    // dark window never keeps the light capsule it was built with.
    [self refreshColors];
    if (![self.label.stringValue isEqualToString:message]) {
        self.label.stringValue = message;
        self.toolTip = message;
        [self setAccessibilityValue:message];
        NSAccessibilityPostNotification(self, NSAccessibilityValueChangedNotification);
    }
}
- (void)refreshColors {
    BOOL dark = MWDarkView(self);
    BOOL contrast = MWIncreaseContrast();
    unsigned fg, bg;
    if ([self.state isEqualToString:@"ready"]) {
        fg = dark ? (contrast ? 0xbbffd3 : 0x9aefb7) : (contrast ? 0x0a4524 : 0x145c32);
        bg = dark ? 0x173c29 : 0xdef5e6;
    } else if ([self.state isEqualToString:@"partial"]) {
        fg = dark ? (contrast ? 0xffe7ad : 0xffdc95) : (contrast ? 0x513600 : 0x754700);
        bg = dark ? 0x453319 : 0xfff0cf;
    } else {
        fg = dark ? (contrast ? 0xffffff : 0xe2e2e8) : (contrast ? 0x202026 : 0x50505b);
        bg = dark ? 0x353539 : 0xeeeef2;
    }
    self.label.textColor = MWColor(fg);
    self.icon.contentTintColor = self.label.textColor;
    self.fill = MWColor(bg);
    self.needsDisplay = YES;
}
- (void)viewDidChangeEffectiveAppearance {
    [super viewDidChangeEffectiveAppearance];
    [self refreshColors];
}
- (void)viewDidMoveToWindow {
    [super viewDidMoveToWindow];
    [self refreshColors];
}
- (void)drawRect:(NSRect)dirty {
    NSRect rect = NSInsetRect(self.bounds, 1, 1);
    NSBezierPath *pill = [NSBezierPath bezierPathWithRoundedRect:rect xRadius:NSHeight(rect) / 2
                                                        yRadius:NSHeight(rect) / 2];
    [self.fill setFill];
    [pill fill];
    if (MWIncreaseContrast()) {
        [self.label.textColor setStroke];
        pill.lineWidth = 1.5;
        [pill stroke];
    }
}
- (void)layout {
    [super layout];
    CGFloat h = NSHeight(self.bounds), textHeight = ceil(self.label.fittingSize.height);
    self.icon.frame = NSMakeRect(8, floor((h - 16) / 2), 16, 16);
    self.label.frame = NSMakeRect(28, floor((h - textHeight) / 2), MAX(0, NSWidth(self.bounds) - 36), textHeight);
}
@end

static const CGFloat MWGlassSidebarRadius = 20;
static const CGFloat MWGlassSearchRadius = 19;

// Resolve AppKit's macOS 26 class at runtime so older SDKs can build the
// same binary without a link-time dependency on the new class.
@protocol MWGlassHost
@property(nonatomic) CGFloat cornerRadius;
@property(nonatomic, strong) NSView *contentView;
@end

// One glass host for both shells. macOS 26 keeps NSGlassEffectView; earlier
// systems get an NSVisualEffectView with the same corner radius so the native
// shell never silently disappears on macOS 13-25. `content` sits inside a
// plain host so MWLayout can offset it from the panel's edges.
static NSView *MWGlass(NSView *content, CGFloat radius, NSVisualEffectMaterial material) {
    MWFlipped *host = [MWFlipped new];
    host.autoresizingMask = NSViewWidthSizable | NSViewHeightSizable;
    content.autoresizingMask = NSViewNotSizable;
    [host addSubview:content];
    NSView *glass = nil;
    if (@available(macOS 26.0, *)) {
        NSView<MWGlassHost> *effect = [[NSClassFromString(@"NSGlassEffectView") alloc] initWithFrame:NSZeroRect];
        effect.cornerRadius = radius;
        effect.contentView = host;
        glass = effect;
    }
    if (!glass) {
        NSVisualEffectView *effect = [[NSVisualEffectView alloc] initWithFrame:NSZeroRect];
        effect.material = material;
        effect.state = NSVisualEffectStateFollowsWindowActiveState;
        effect.blendingMode = NSVisualEffectBlendingModeBehindWindow;
        effect.wantsLayer = YES;
        effect.layer.cornerRadius = radius;
        effect.layer.masksToBounds = YES;
        [effect addSubview:host];
        glass = effect;
    }
    glass.hidden = YES;  // Tk reports its reserved rectangle after mapping the window.
    return glass;
}

@implementation MWChrome
- (instancetype)initWithWindow:(NSWindow *)window {
    self = [super init];
    if (!self) return nil;
    _window = window;
    _events = [NSMutableArray array];
    _sidebar = [MWFlipped new];
    _bar = [MWFlipped new];
    _sidebarGlass = MWGlass(_sidebar, MWGlassSidebarRadius, NSVisualEffectMaterialSidebar);
    _searchGlass = MWGlass(_bar, MWGlassSearchRadius, NSVisualEffectMaterialHeaderView);
    if (!_sidebarGlass || !_searchGlass) return nil;

    _buttons = [NSMutableDictionary dictionary];
    _brandMark = [NSImageView imageViewWithImage:MWSymbol(@"music.note", MWTypeSize(MWTypeBrandIcon), NSFontWeightSemibold)];
    _brandMark.contentTintColor = NSColor.systemPinkColor;
    [_brandMark setAccessibilityElement:NO];
    _brand = MWLabel(@"Music", MWTypeSize(MWTypeBrand), NSFontWeightBold, NSColor.labelColor);
    [_sidebar addSubview:_brandMark];
    [_sidebar addSubview:_brand];
    NSMutableArray *headings = [NSMutableArray array];
    for (NSString *name in @[@"探索", @"资料库", @"工作台", @"解密服务"]) {
        NSTextField *heading = MWLabel(name, MWTypeSize(MWTypeCaption), NSFontWeightSemibold, NSColor.secondaryLabelColor);
        [_sidebar addSubview:heading];
        [headings addObject:heading];
    }
    _headings = headings;
    NSArray *items = @[
        @[@"discover", @"搜索发现", @"magnifyingglass"],
        @[@"library", @"我的音乐库", @"music.note.list"],
        @[@"tags", @"标签与歌词", @"tag"],
        @[@"queue", @"下载与任务", @"arrow.down.circle"],
        @[@"convert", @"本地转码", @"waveform"],
        @[@"extensions", @"扩展中心", @"puzzlepiece.extension"],
        @[@"settings", @"设置", @"gearshape"],
        // The Tk bridge replaces this caption once it reports the service state.
        @[@"prepare", @"准备下载环境", @"shippingbox"],
        @[@"refresh", @"刷新服务状态", @"arrow.clockwise"],
        @[@"update", @"发现新版本", @"arrow.up.right.circle"]
    ];
    for (NSArray<NSString *> *item in items) {
        MWNavButton *b = [[MWNavButton alloc] initWithFrame:NSZeroRect];
        b.key = item[0];
        b.title = item[1];
        b.symbol = item[2];
        b.image = MWSymbol(b.symbol, MWTypeSize(MWTypeNavIcon), NSFontWeightMedium);
        b.imagePosition = NSImageLeft;
        b.imageScaling = NSImageScaleProportionallyDown;
        b.bordered = NO;
        b.alignment = NSTextAlignmentLeft;
        b.font = MWFont(MWTypeBody, NSFontWeightMedium);
        b.lineBreakMode = NSLineBreakByTruncatingTail;
        // A borderless button draws no ring by default, so Tab would look dead.
        b.focusRingType = NSFocusRingTypeExterior;
        b.target = self;
        b.action = @selector(activate:);
        b.toolTip = b.title;
        [b setAccessibilityElement:YES];
        [b setAccessibilityRole:NSAccessibilityButtonRole];
        [b setAccessibilityLabel:b.title];
        b.hidden = [b.key isEqualToString:@"update"];
        _buttons[b.key] = b;
        [_sidebar addSubview:b];
    }
    _separator = [NSBox new];
    _separator.boxType = NSBoxSeparator;
    [_sidebar addSubview:_separator];
    _serviceBadge = [[MWServiceBadge alloc] initWithFrame:NSZeroRect];
    [_sidebar addSubview:_serviceBadge];

    _query = [[MWSearchField alloc] initWithFrame:NSZeroRect];
    _query.owner = self;
    _query.placeholderString = @"搜索歌曲、艺人、专辑或链接";
    [_query setAccessibilityElement:YES];
    [_query setAccessibilityLabel:@"搜索歌曲、艺人、专辑或链接"];
    _query.sendsWholeSearchString = YES;
    _query.sendsSearchStringImmediately = NO;
    _query.delegate = self;
    _query.target = self;
    _query.action = @selector(searchEntered:);
    [_bar addSubview:_query];
    _kind = [self makePopup:@"搜索类型"];
    [_kind addItemsWithTitles:@[@"综合", @"歌曲", @"专辑"]];
    _country = [self makePopup:@"商店地区"];
    _submit = [NSButton buttonWithTitle:@"搜索 / 解析" target:self action:@selector(submitSearch:)];
    _submit.bezelStyle = NSBezelStyleRounded;
    [_submit setAccessibilityElement:YES];
    [_submit setAccessibilityLabel:_submit.title];
    [_bar addSubview:_submit];
    _query.nextKeyView = _kind;
    _kind.nextKeyView = _country;
    _country.nextKeyView = _submit;

    [window.contentView addSubview:_sidebarGlass positioned:NSWindowAbove relativeTo:nil];
    [window.contentView addSubview:_searchGlass positioned:NSWindowAbove relativeTo:nil];
    [self installQueueControls];
    [self linkKeyViews];
    // Publish only our own containers. Replacing accessibilityChildren on a Tk
    // or AppKit class changes every window and survives detaching this bridge.
    [_sidebar setAccessibilityElement:YES];
    [_sidebar setAccessibilityRole:NSAccessibilityGroupRole];
    [_sidebar setAccessibilityLabel:@"工作台导航"];
    [_bar setAccessibilityElement:YES];
    [_bar setAccessibilityRole:NSAccessibilityGroupRole];
    [_bar setAccessibilityLabel:@"目录搜索"];
    NSAccessibilityPostNotification(window, NSAccessibilityLayoutChangedNotification);
    [NSWorkspace.sharedWorkspace.notificationCenter addObserver:self selector:@selector(displayOptionsChanged:)
        name:NSWorkspaceAccessibilityDisplayOptionsDidChangeNotification object:nil];
    MWReloadDisplayOptions();
    // Tk draws its own entries inside one NSView. Give first responder back
    // to that view when a click leaves the native field editor for Tk content.
    __weak MWChrome *weakController = self;
    _contentClickMonitor = [NSEvent addLocalMonitorForEventsMatchingMask:NSEventMaskLeftMouseDown
        handler:^NSEvent *(NSEvent *event) {
            MWChrome *c = weakController;
            NSWindow *w = c.window;
            if (w && event.window == w && !w.attachedSheet &&
                (c.query.currentEditor || (c.linksScroll && w.firstResponder == c.linksScroll.documentView))) {
                NSView *root = w.contentView;
                NSPoint p = [root convertPoint:event.locationInWindow fromView:nil];
                if (NSPointInRect(p, root.bounds) && !NSPointInRect(p, c.searchGlass.frame) &&
                    !NSPointInRect(p, c.sidebarGlass.frame) &&
                    (!c.linksScroll || c.linksScroll.hidden || !NSPointInRect(p, c.linksScroll.frame))) [w makeFirstResponder:root];
            }
            return event;
        }];
    return self;
}
- (NSPopUpButton *)makePopup:(NSString *)label {
    NSPopUpButton *popup = [[NSPopUpButton alloc] initWithFrame:NSZeroRect pullsDown:NO];
    [popup setAccessibilityElement:YES];
    [popup setAccessibilityLabel:label];
    popup.toolTip = label;
    popup.target = self;
    popup.action = @selector(searchChanged:);
    [self.bar addSubview:popup];
    return popup;
}
- (void)emit:(NSString *)key { if (key) [self.events addObject:key]; }
- (void)displayOptionsChanged:(NSNotification *)notice {
    MWReloadDisplayOptions();
    for (MWNavButton *button in self.buttons.allValues) button.needsDisplay = YES;
    [self.serviceBadge refreshColors];
}
// Close the Tab ring explicitly: sidebar → search bar → queue toolbar → sidebar.
// AppKit skips hidden and disabled links, so the ring stays usable while the
// queue toolbar is parked on another page.
- (void)linkKeyViews {
    NSArray<NSString *> *order = @[@"discover", @"library", @"tags", @"queue", @"convert",
                                   @"extensions", @"settings", @"prepare", @"refresh", @"update"];
    NSView *previous = nil;
    for (NSString *key in order) {
        NSView *button = self.buttons[key];
        if (!button) continue;
        if (previous) previous.nextKeyView = button;
        previous = button;
    }
    if (previous) previous.nextKeyView = self.query;
    self.submit.nextKeyView = self.queueButtons[@"queueStart"] ?: self.buttons[@"discover"];
    NSView *last = self.queueButtons[@"queueCopy"] ?: self.submit;
    last.nextKeyView = self.buttons[@"discover"];
}
- (void)activate:(MWNavButton *)sender { [self emit:sender.key]; }
- (void)controlTextDidChange:(NSNotification *)notice {
    if ([(NSTextView *)self.query.currentEditor hasMarkedText]) return;
    [self emit:@"searchChanged"];
}
- (void)searchChanged:(id)sender { [self emit:@"searchChanged"]; }
- (void)searchEntered:(id)sender {
    // The field also sends its action for the clear affordance.
    if (self.query.stringValue.length && self.submit.enabled) [self emit:@"search"];
}
- (void)submitSearch:(id)sender { [self emit:@"search"]; }
- (void)queueButtonPressed:(NSButton *)button {
    if (!button.enabled || button.isHiddenOrHasHiddenAncestor) return;
    [self emit:button.identifier];
}
- (void)queueSectionChanged:(NSSegmentedControl *)sender {
    if (sender.enabled && !sender.isHiddenOrHasHiddenAncestor && sender.selectedSegment >= 0)
        [self emit:sender.selectedSegment == 0 ? @"queueDownloads" : @"queueResults"];
}
- (void)installQueueControls {
    self.queueGroups = @[[MWFlipped new], [MWFlipped new], [MWFlipped new]];
    self.queueSlots = [NSMutableArray array];
    self.queueButtons = [NSMutableDictionary dictionary];
    for (MWFlipped *view in self.queueGroups) {
        view.hidden = YES;
        [self.queueSlots addObject:[NSValue valueWithRect:NSZeroRect]];
        [self.window.contentView addSubview:view positioned:NSWindowAbove relativeTo:nil];
    }
    NSSegmentedControl *segments = [[NSSegmentedControl alloc] initWithFrame:NSZeroRect];
    self.queueSegments = segments;
    segments.segmentCount = 2;
    segments.trackingMode = NSSegmentSwitchTrackingSelectOne;
    segments.segmentStyle = NSSegmentStyleRounded;
    segments.target = self;
    segments.action = @selector(queueSectionChanged:);
    segments.selectedSegment = 0;
    [segments setAccessibilityLabel:@"任务视图"];
    NSArray *labels = @[@"下载队列", @"转码与成品"];
    for (NSInteger i = 0; i < segments.segmentCount; ++i) {
        [segments setLabel:labels[i] forSegment:i];
        [segments setImage:MWSymbol(MWSectionSymbols()[i], 13, NSFontWeightMedium) forSegment:i];
        [segments setToolTip:labels[i] forSegment:i];
    }
    [self.queueGroups[1] addSubview:segments];
    self.queueLogs = @[[NSTextView scrollableTextView], [NSTextView scrollableTextView]];
    for (NSScrollView *scroll in self.queueLogs) {
        scroll.borderType = NSNoBorder;
        scroll.hasVerticalScroller = YES;
        scroll.hasHorizontalScroller = NO;
        scroll.autohidesScrollers = YES;
        scroll.hidden = scroll != self.queueLogs.firstObject;
        scroll.wantsLayer = YES;
        scroll.layer.cornerRadius = 8;
        scroll.layer.masksToBounds = YES;
        NSTextView *text = scroll.documentView;
        text.editable = NO;
        text.selectable = YES;
        text.richText = NO;
        text.font = [NSFont monospacedSystemFontOfSize:12 weight:NSFontWeightRegular];
        text.backgroundColor = scroll.backgroundColor = NSColor.controlBackgroundColor;
        text.textColor = NSColor.labelColor;
        text.textContainerInset = NSMakeSize(6, 7);
        text.textContainer.widthTracksTextView = YES;
        [text setAccessibilityLabel:scroll.hidden ? @"服务日志" : @"任务日志"];
        [self.queueGroups[2] addSubview:scroll];
    }
    NSView *previous = nil;
    for (NSArray<NSString *> *item in MWQueueItems()) {
        NSButton *button = [NSButton buttonWithTitle:item[1] target:self action:@selector(queueButtonPressed:)];
        button.identifier = item[0];
        button.bezelStyle = NSBezelStyleRounded;
        button.font = [NSFont systemFontOfSize:13 weight:NSFontWeightRegular];
        button.image = MWSymbol(item[3], 13, NSFontWeightMedium);
        button.imagePosition = NSImageLeft;
        button.imageHugsTitle = YES;
        button.imageScaling = NSImageScaleProportionallyDown;
        button.toolTip = item[1];
        [button setAccessibilityLabel:item[1]];
        if ([item[0] isEqualToString:@"queueStart"]) button.bezelColor = NSColor.systemPinkColor;
        if ([item[0] isEqualToString:@"queueLog"]) {
            previous.nextKeyView = segments;
            previous = segments;
        }
        previous.nextKeyView = button;
        previous = button;
        self.queueButtons[item[0]] = button;
        [self.queueGroups[self.queueButtons.count <= 5 ? 0 : 2] addSubview:button];
    }
}
- (void)layoutQueueGroup:(NSInteger)group {
    MWFlipped *host = self.queueGroups[group];
    CGFloat width = NSWidth(host.bounds), height = NSHeight(host.bounds);
    if (width <= 0 || height <= 0) return;
    if (group == 1) {
        NSSegmentedControl *segments = self.queueSegments;
        CGFloat w = MIN(width, 246), h = MIN(height, MAX(26, segments.fittingSize.height));
        for (NSInteger i = 0; i < segments.segmentCount; ++i) [segments setWidth:MAX(1, floor((w - 8) / 2)) forSegment:i];
        segments.frame = NSMakeRect(0, floor((height - h) / 2), w, h);
        return;
    }
    NSArray *items = MWQueueItems();
    NSInteger start = group == 0 ? 0 : 5, end = group == 0 ? 5 : (NSInteger)items.count;
    if (group == 2) {
        CGFloat bar = MIN(36, height);
        for (NSScrollView *scroll in self.queueLogs)
            scroll.frame = NSMakeRect(0, bar, width, MAX(0, height - bar - 4));
        height = bar;
        self.queueButtons[@"queueScroll"].hidden = self.queueLogExpanded;
        self.queueButtons[@"queueCopy"].hidden = self.queueLogExpanded;
        if (self.queueLogExpanded) end -= 2;
    }
    CGFloat gap = 6, needed = 0, widths[9] = {0};
    // Preserve full VoiceOver labels and help when narrow windows need shorter captions.
    for (NSInteger mode = 0; mode < 3; ++mode) {
        needed = gap * (end - start - 1);
        for (NSInteger i = start; i < end; ++i) {
            NSArray *item = items[i];
            NSButton *button = self.queueButtons[item[0]];
            button.title = i == 5 && self.queueLogExpanded ? @"收起服务日志" : item[mode == 0 ? 1 : 2];
            if ([item[0] isEqual:@"queueScroll"] && self.queueLogPaused)
                button.title = mode == 0 ? @"恢复自动滚动" : @"恢复滚动";
            button.imagePosition = mode == 2 && i > start ? NSImageOnly : NSImageLeft;
            widths[i] = ceil(button.cell.cellSize.width) + 2;
            needed += widths[i];
        }
        if (needed <= width) break;
    }
    CGFloat available = MAX(1, width - gap * (end - start - 1));
    CGFloat scale = MIN(1, available / MAX(1, needed - gap * (end - start - 1)));
    CGFloat x = 0;
    for (NSInteger i = start; i < end; ++i) {
        NSButton *button = self.queueButtons[items[i][0]];
        CGFloat w = floor(widths[i] * scale), h = MIN(height, MAX(26, button.cell.cellSize.height));
        if (i == 4) x = MAX(x, width - w);
        button.frame = NSMakeRect(x, floor((height - h) / 2), w, h);
        x += w + gap;
    }
}
- (void)layoutSidebar {
    CGFloat width = NSWidth(self.sidebar.bounds), height = NSHeight(self.sidebar.bounds);
    if (width < 1 || height < 1) return;
    CGFloat rowHeight = MIN(34, MAX(22, floor((height - (height >= 530 ? 205 : 174)) / 10)));
    CGFloat left = 8, rowWidth = MAX(0, width - 2 * left);
    CGFloat gap = height >= 530 ? 10 : 4;
    CGFloat y = height >= 530 ? 14 : 7;
    self.brandMark.frame = NSMakeRect(15, y + 2, 24, 27);
    self.brand.frame = NSMakeRect(44, y, MAX(0, width - 54), 31);
    y += 35 + gap;
    NSArray *groups = @[@[@"discover"], @[@"library", @"tags"], @[@"queue", @"convert", @"extensions", @"settings"]];
    for (NSUInteger i = 0; i < groups.count; ++i) {
        self.headings[i].frame = NSMakeRect(17, y, rowWidth - 10, 16);
        y += 18;
        for (NSString *key in groups[i]) {
            self.buttons[key].frame = NSMakeRect(left, y, rowWidth, rowHeight);
            y += rowHeight;
        }
        y += gap;
    }
    CGFloat statusHeight = 30;
    CGFloat footerHeight = 6 + 17 + statusHeight + (self.buttons[@"update"].hidden ? 2 : 3) * rowHeight + 6;
    CGFloat bottom = MAX(y, height - footerHeight - 4);
    self.separator.frame = NSMakeRect(17, bottom, MAX(0, width - 34), 1);
    bottom += 7;
    self.headings[3].frame = NSMakeRect(17, bottom, rowWidth - 10, 16);
    bottom += 17;
    CGFloat badgeWidth = MAX(0, width - 24);
    self.serviceBadge.frame = NSMakeRect(12, bottom + 1, badgeWidth, statusHeight - 3);
    self.serviceBadge.needsLayout = YES;
    [self.serviceBadge layoutSubtreeIfNeeded];
    bottom += statusHeight;
    for (NSString *key in @[@"prepare", @"refresh", @"update"]) {
        self.buttons[key].frame = NSMakeRect(left, bottom, rowWidth, rowHeight);
        bottom += rowHeight;
    }
}
- (void)layoutSearch {
    CGFloat width = NSWidth(self.bar.bounds), height = NSHeight(self.bar.bounds);
    if (width < 1 || height < 1) return;
    CGFloat gap = width > 450 ? 7 : 3;
    CGFloat x = MAX(0, width - 10);
    for (NSControl *control in @[self.submit, self.country, self.kind]) {
        CGFloat w = control == self.submit ? 91 : (control == self.kind ? 72 : 61);
        CGFloat h = MIN(height, MAX(24, control.fittingSize.height));
        x -= w;
        control.frame = NSMakeRect(x, floor((height - h) / 2), w, h);
        x -= gap;
    }
    CGFloat h = MIN(height, MAX(26, self.query.fittingSize.height));
    self.query.frame = NSMakeRect(10, floor((height - h) / 2), MAX(1, x - 10), h);
}
@end

// Tk logical units are relative to the top left of its root. The AppKit parent
// can be flipped or unflipped, and its bounds are points, including on Retina.
static NSRect MWParentFrame(NSView *parent, NSRect slot, CGFloat tkWidth, CGFloat tkHeight) {
    NSRect b = parent.bounds;
    CGFloat sx = NSWidth(b) / tkWidth, sy = NSHeight(b) / tkHeight;
    return NSMakeRect(NSMinX(b) + NSMinX(slot) * sx,
        parent.isFlipped ? NSMinY(b) + NSMinY(slot) * sy : NSMaxY(b) - NSMaxY(slot) * sy,
        NSWidth(slot) * sx, NSHeight(slot) * sy);
}

void *mw_glass_attach(const char *title) {
    if (!NSThread.isMainThread || !title || !title[0]) return NULL;
    @autoreleasepool {
        NSString *unique = MWText(title);
        NSWindow *window = nil;
        for (NSWindow *candidate in NSApp.windows) {
            if ([candidate.title isEqualToString:unique]) {
                if (window) return NULL;
                window = candidate;
            }
        }
        if (!window.contentView) return NULL;
        MWChrome *controller = [[MWChrome alloc] initWithWindow:window];
        return (__bridge_retained void *)controller;
    }
}

const char *mw_glass_events(void *handle) {
    MWChrome *c = (__bridge MWChrome *)handle;
    if (!c.events.count) return "[]";
    NSMutableData *json = [[NSJSONSerialization dataWithJSONObject:c.events options:0 error:NULL] mutableCopy];
    [json appendBytes:"" length:1];
    c.eventBuffer = json;
    [c.events removeAllObjects];
    return c.eventBuffer.bytes;
}

static void MWLayout(void *handle, BOOL search, double x, double y, double w, double h,
                     double rootW, double rootH) {
    MWChrome *c = (__bridge MWChrome *)handle;
    NSView *parent = c.window.contentView;
    if (!parent || !NSThread.isMainThread) return;
    NSView *glass = search ? c.searchGlass : c.sidebarGlass;
    if (rootW <= 0 || rootH <= 0 || w <= 0 || h <= 0) {
        glass.hidden = YES;
        return;
    }
    NSRect slot = NSMakeRect(x, y, w, h);
    NSRect frame = MWParentFrame(parent, slot, rootW, rootH);
    frame = NSInsetRect(frame, MIN(search ? 7 : 6, NSWidth(frame) / 4),
                               MIN(search ? 4 : 7, NSHeight(frame) / 4));
    glass.frame = frame;
    glass.hidden = NO;
    [glass layoutSubtreeIfNeeded];
    // The content host has no intrinsic size. This also covers the first layout
    // when Tk maps the two slots before AppKit performs its normal layout pass.
    NSView *content = search ? c.bar : c.sidebar;
    [content setFrameSize:glass.bounds.size];
    if (search) {
        c.searchSlot = slot;
        [c layoutSearch];
    } else {
        c.sidebarSlot = slot;
        [c layoutSidebar];
    }
}

void mw_glass_layout(void *handle, double x, double y, double w, double h, double rootW, double rootH) {
    MWLayout(handle, NO, x, y, w, h, rootW, rootH);
}

void mw_glass_search_layout(void *handle, double x, double y, double w, double h, double rootW, double rootH) {
    MWLayout(handle, YES, x, y, w, h, rootW, rootH);
}

void mw_glass_queue_layout(void *handle, int group, double x, double y, double w, double h,
                           double rootW, double rootH) {
    MWChrome *c = (__bridge MWChrome *)handle;
    if (!c || !NSThread.isMainThread || !c.window.contentView || group < 0 || group >= 3) return;
    NSView *view = c.queueGroups[group];
    NSRect slot = (rootW > 0 && rootH > 0 && w > 0 && h > 0) ? NSMakeRect(x, y, w, h) : NSZeroRect;
    c.queueSlots[group] = [NSValue valueWithRect:slot];
    NSRect frame = NSIsEmptyRect(slot) ? NSZeroRect : MWParentFrame(c.window.contentView, slot, rootW, rootH);
    BOOL changed = !NSEqualRects(view.frame, frame);
    view.frame = frame;
    view.hidden = NSIsEmptyRect(slot) || ![c.selected isEqualToString:@"queue"];
    if (changed) [c layoutQueueGroup:group];
}

void mw_glass_queue_state(void *handle, int enabledMask, int selectedTab, int logExpanded, int paused) {
    MWChrome *c = (__bridge MWChrome *)handle;
    if (!c || !NSThread.isMainThread) return;
    NSInteger bit = 0;
    for (NSArray *item in MWQueueItems()) c.queueButtons[item[0]].enabled = (enabledMask & (1 << bit++)) != 0;
    if (selectedTab == 0 || selectedTab == 1) c.queueSegments.selectedSegment = selectedTab;
    if (c.queueLogPaused != (paused != 0)) {
        c.queueLogPaused = paused != 0;
        NSButton *toggle = c.queueButtons[@"queueScroll"];
        toggle.image = MWSymbol(paused ? @"play" : @"pause", 13, NSFontWeightMedium);
        toggle.toolTip = paused ? @"恢复自动滚动" : @"暂停自动滚动";
        [toggle setAccessibilityLabel:toggle.toolTip];
        if (!paused) {
            NSTextView *text = c.queueLogs.firstObject.documentView;
            [text scrollRangeToVisible:NSMakeRange(text.string.length, 0)];
        }
        [c layoutQueueGroup:2];
    }
    if (c.queueLogExpanded != (logExpanded != 0)) {
        c.queueLogs[0].hidden = logExpanded != 0;
        c.queueLogs[1].hidden = logExpanded == 0;
        c.queueLogExpanded = logExpanded != 0;
        NSButton *log = c.queueButtons[@"queueLog"];
        NSString *label = c.queueLogExpanded ? @"收起服务日志" : @"展开服务日志";
        log.image = MWSymbol(c.queueLogExpanded ? @"chevron.down" : @"chevron.right", 13, NSFontWeightMedium);
        log.toolTip = label;
        [log setAccessibilityLabel:label];
        [c layoutQueueGroup:2];
    }
}

void mw_glass_queue_log(void *handle, const char *value) {
    MWChrome *c = (__bridge MWChrome *)handle;
    if (!c || !NSThread.isMainThread) return;
    NSScrollView *scroll = c.queueLogs[c.queueLogExpanded ? 1 : 0];
    NSTextView *text = scroll.documentView;
    NSString *updated = MWText(value);
    NSPoint origin = scroll.contentView.bounds.origin;
    // Append in place to preserve selection. Replace only on buffer rotation.
    if ([updated hasPrefix:text.string]) {
        NSUInteger length = text.string.length;
        [text replaceCharactersInRange:NSMakeRange(length, 0) withString:[updated substringFromIndex:length]];
    } else {
        text.string = updated;
    }
    if (c.queueLogExpanded || !c.queueLogPaused)
        [text scrollRangeToVisible:NSMakeRange(updated.length, 0)];
    else
        [scroll.contentView scrollToPoint:origin];
}

void mw_glass_sidebar_state(void *handle, const char *selected, const char *service, const char *serviceState,
                            const char *serviceTitle, const char *serviceSymbol, int serviceEnabled,
                            const char *updateTitle) {
    MWChrome *c = (__bridge MWChrome *)handle;
    if (!c || !NSThread.isMainThread) return;
    c.selected = MWText(selected);
    if (![c.selected isEqualToString:@"queue"]) c.taskTableScroll.hidden = YES;
    if (![c.selected isEqualToString:@"queue"] && c.linksScroll) {
        if (c.window.firstResponder == c.linksScroll.documentView) [c.window makeFirstResponder:c.window.contentView];
        c.linksScroll.hidden = YES;
    }
    for (NSView *view in c.queueGroups) view.hidden = ![c.selected isEqualToString:@"queue"] || NSIsEmptyRect(view.frame);
    for (MWNavButton *button in c.buttons.allValues) {
        BOOL chosen = [button.key isEqualToString:c.selected];
        if (button.chosen != chosen) {
            button.chosen = chosen;
            button.font = [NSFont systemFontOfSize:13 weight:chosen ? NSFontWeightSemibold : NSFontWeightMedium];
            button.contentTintColor = chosen ? NSColor.systemPinkColor : nil;
            button.needsDisplay = YES;
            NSAccessibilityPostNotification(button, NSAccessibilityValueChangedNotification);
        }
    }
    [c.serviceBadge updateState:MWText(serviceState) message:MWText(service)];
    MWNavButton *serviceButton = c.buttons[@"prepare"];
    NSString *actionTitle = MWText(serviceTitle), *actionSymbol = MWText(serviceSymbol);
    if (![serviceButton.title isEqualToString:actionTitle]) {
        serviceButton.title = actionTitle;
        serviceButton.toolTip = actionTitle;
        [serviceButton setAccessibilityLabel:actionTitle];
        NSAccessibilityPostNotification(serviceButton, NSAccessibilityTitleChangedNotification);
    }
    if (![serviceButton.symbol isEqualToString:actionSymbol]) {
        serviceButton.symbol = actionSymbol;
        serviceButton.image = MWSymbol(actionSymbol, 15, NSFontWeightMedium);
    }
    serviceButton.enabled = serviceEnabled != 0;
    MWNavButton *update = c.buttons[@"update"];
    NSString *title = MWText(updateTitle);
    update.hidden = !title.length;
    if (title.length) {
        update.title = title;
        update.toolTip = title;
        [update setAccessibilityLabel:title];
    }
    [c layoutSidebar];
}

void mw_glass_search_state(void *handle, const char *query, const char *kind, const char *country,
                           const char *countriesJSON, int enabled) {
    MWChrome *c = (__bridge MWChrome *)handle;
    if (!c || !NSThread.isMainThread) return;
    NSString *text = MWText(query);
    NSTextView *editor = (NSTextView *)c.query.currentEditor;
    if (!editor.hasMarkedText && ![c.query.stringValue isEqualToString:text]) {
        c.query.stringValue = text;
    }
    NSString *kindTitle = MWText(kind);
    if (![c.kind.titleOfSelectedItem isEqualToString:kindTitle]) [c.kind selectItemWithTitle:kindTitle];
    NSData *data = [MWText(countriesJSON) dataUsingEncoding:NSUTF8StringEncoding];
    id values = [NSJSONSerialization JSONObjectWithData:data options:0 error:NULL];
    if ([values isKindOfClass:NSArray.class] && ![c.countryChoices isEqual:values]) {
        NSMutableArray *choices = [NSMutableArray array];
        for (id value in values) {
            if ([value isKindOfClass:NSString.class] && [value length]) [choices addObject:value];
        }
        [c.country removeAllItems];
        [c.country addItemsWithTitles:choices];
        c.countryChoices = choices;
    }
    NSString *store = MWText(country);
    if (![c.country.titleOfSelectedItem isEqualToString:store]) [c.country selectItemWithTitle:store];
    c.submit.enabled = enabled != 0;
}

const char *mw_glass_search_value(void *handle, const char *field) {
    MWChrome *c = (__bridge MWChrome *)handle;
    if (!c || !NSThread.isMainThread) return "";
    NSString *key = MWText(field);
    NSString *value = @"";
    if ([key isEqualToString:@"query"]) value = c.query.stringValue;
    else if ([key isEqualToString:@"type"]) value = c.kind.titleOfSelectedItem;
    else if ([key isEqualToString:@"country"]) value = c.country.titleOfSelectedItem;
    NSMutableData *bytes = [[(value ?: @"") dataUsingEncoding:NSUTF8StringEncoding] mutableCopy];
    [bytes appendBytes:"" length:1];
    c.valueBuffer = bytes;
    return c.valueBuffer.bytes;
}

int mw_glass_press(void *handle, const char *key) {
    MWChrome *c = (__bridge MWChrome *)handle;
    if (!c.window || !NSThread.isMainThread || c.window.attachedSheet) return 0;
    NSString *action = MWText(key);
    if ([action isEqualToString:@"searchFocus"]) {
        if (c.searchGlass.hidden) return 0;
        [c emit:@"searchEditing"];
        return [c.window makeFirstResponder:c.query];
    }
    if ([action isEqualToString:@"queueDownloads"] || [action isEqualToString:@"queueResults"]) {
        NSSegmentedControl *segments = c.queueSegments;
        if (segments.isHiddenOrHasHiddenAncestor || !segments.enabled) return 0;
        segments.selectedSegment = [action isEqualToString:@"queueDownloads"] ? 0 : 1;
        return [segments sendAction:segments.action to:segments.target] ? 1 : 0;
    }
    NSButton *button = [action isEqualToString:@"search"] ? c.submit : (c.queueButtons[action] ?: c.buttons[action]);
    if (!button || button.isHiddenOrHasHiddenAncestor || !button.enabled) return 0;
    [button performClick:nil];
    return 1;
}

int mw_glass_dark(void *handle) {
    MWChrome *c = (__bridge MWChrome *)handle;
    return c.window && MWDark(c.window);
}

int mw_glass_contrast(void *handle) {
    return handle && NSWorkspace.sharedWorkspace.accessibilityDisplayShouldIncreaseContrast;
}

int mw_glass_appearance(void *handle, const char *mode) {
    MWChrome *c = (__bridge MWChrome *)handle;
    if (!c.window || !NSThread.isMainThread) return 0;
    NSString *value = MWText(mode);
    if ([value isEqualToString:@"light"]) c.window.appearance = [NSAppearance appearanceNamed:NSAppearanceNameAqua];
    else if ([value isEqualToString:@"dark"]) c.window.appearance = [NSAppearance appearanceNamed:NSAppearanceNameDarkAqua];
    else if ([value isEqualToString:@"system"]) c.window.appearance = nil;
    else return 0;
    [c.serviceBadge refreshColors];
    return 1;
}

static NSArray *MWRGB(NSColor *color) {
    NSColor *rgb = [color colorUsingColorSpace:NSColorSpace.sRGBColorSpace];
    return @[@(lround(rgb.redComponent * 255)), @(lround(rgb.greenComponent * 255)),
             @(lround(rgb.blueComponent * 255))];
}

static NSDictionary *MWBadgeInfo(MWServiceBadge *badge) {
    NSView *root = badge.window.contentView;
    NSRect frame = [badge convertRect:badge.bounds toView:root];
    NSRect contentOnScreen = [badge.window convertRectToScreen:[root convertRect:root.bounds toView:nil]];
    CGFloat y = root.isFlipped ? NSMinY(frame) - NSMinY(root.bounds) : NSMaxY(root.bounds) - NSMaxY(frame);
    return @{@"state":badge.state, @"symbol":badge.symbol, @"text":badge.label.stringValue,
             @"label_width":@(NSWidth(badge.label.bounds)),
             @"text_width":@(ceil(badge.label.attributedStringValue.size.width)),
             @"icon_visible":@(badge.icon.image != nil && !badge.icon.isHiddenOrHasHiddenAncestor),
             @"foreground":MWRGB(badge.label.textColor), @"background":MWRGB(badge.fill),
             @"accessibility_label":badge.accessibilityLabel ?: @"",
             @"accessibility_value":badge.accessibilityValue ?: @"",
             @"content_frame":MWRect(NSMakeRect(NSMinX(frame) - NSMinX(root.bounds), y,
                                                NSWidth(frame), NSHeight(frame))),
             @"window_frame_screen":MWRect(badge.window.frame), @"content_frame_screen":MWRect(contentOnScreen),
             @"content_size":@[@(NSWidth(root.bounds)), @(NSHeight(root.bounds))]};
}

static NSDictionary *MWControlInfo(NSControl *control, NSString *title) {
    NSView *root = control.window.contentView;
    NSPoint center = NSMakePoint(NSMidX(control.bounds), NSMidY(control.bounds));
    NSPoint p = [control convertPoint:center toView:root.superview];
    NSView *hit = [root hitTest:p];
    BOOL reachable = hit && (hit == control || [hit isDescendantOf:control] || hit == control.currentEditor);
    return @{@"title":title ?: @"", @"accessibility_label":control.accessibilityLabel ?: @"",
             @"enabled":@(control.enabled), @"visible":@(!control.isHiddenOrHasHiddenAncestor),
             @"hit_test":@(reachable), @"frame":MWRect(control.frame)};
}

static NSDictionary *MWQueueInfo(MWChrome *c) {
    NSMutableDictionary *groups = [NSMutableDictionary dictionary];
    NSArray *groupNames = @[@"toolbar", @"sections", @"logs"];
    for (NSInteger i = 0; i < (NSInteger)groupNames.count; ++i) {
        groups[groupNames[i]] = @{@"frame":MWRect(c.queueSlots[i].rectValue),
                                  @"visible":@(!c.queueGroups[i].isHiddenOrHasHiddenAncestor)};
    }
    NSMutableDictionary *buttons = [NSMutableDictionary dictionary];
    for (NSArray *item in MWQueueItems()) {
        NSButton *button = c.queueButtons[item[0]];
        NSMutableDictionary *info = [MWControlInfo(button, button.title) mutableCopy];
        info[@"class"] = NSStringFromClass(button.class);
        info[@"image_hugs_title"] = @(button.imageHugsTitle);
        info[@"image_only"] = @(button.imagePosition == NSImageOnly);
        info[@"title_rect"] = MWRect([button.cell titleRectForBounds:button.bounds]);
        info[@"image_rect"] = MWRect([button.cell imageRectForBounds:button.bounds]);
        info[@"symbol"] = button.image ? ([item[0] isEqualToString:@"queueLog"] && c.queueLogExpanded ? @"chevron.down" : item[3]) : @"";
        if ([item[0] isEqual:@"queueScroll"] && c.queueLogPaused && button.image) info[@"symbol"] = @"play";
        info[@"tooltip"] = button.toolTip ?: @"";
        buttons[item[0]] = info;
    }
    NSSegmentedControl *tabs = c.queueSegments;
    NSMutableDictionary *segments = [MWControlInfo(tabs, tabs.accessibilityLabel) mutableCopy];
    segments[@"class"] = NSStringFromClass(tabs.class);
    segments[@"selected"] = @(tabs.selectedSegment);
    NSMutableArray *labels = [NSMutableArray array], *symbols = [NSMutableArray array];
    for (NSInteger i = 0; i < tabs.segmentCount; ++i) {
        [labels addObject:[tabs labelForSegment:i] ?: @""];
        [symbols addObject:[tabs imageForSegment:i] ? MWSectionSymbols()[i] : @""];
    }
    segments[@"labels"] = labels;
    segments[@"symbols"] = symbols;
    NSScrollView *scroll = c.queueLogs[c.queueLogExpanded ? 1 : 0];
    NSTextView *text = scroll.documentView;
    NSDictionary *panel = @{@"native":@([text isKindOfClass:NSTextView.class]), @"editable":@(text.editable),
        @"label":text.accessibilityLabel ?: @"", @"visible":@(!text.isHiddenOrHasHiddenAncestor),
        @"length":@(text.string.length), @"frame":MWRect(scroll.frame), @"paused":@(c.queueLogPaused)};
    return @{@"log_panel":panel, @"groups":groups, @"buttons":buttons, @"segments":segments, @"log_expanded":@(c.queueLogExpanded)};
}

const char *mw_glass_snapshot(void *handle) {
    MWChrome *c = (__bridge MWChrome *)handle;
    if (!c.window || !NSThread.isMainThread) return "{}";
    @autoreleasepool {
        NSMutableDictionary *buttons = [NSMutableDictionary dictionary];
        for (NSString *key in c.buttons) {
            MWNavButton *b = c.buttons[key];
            NSMutableDictionary *info = [MWControlInfo(b, b.title) mutableCopy];
            info[@"symbol"] = b.symbol;
            info[@"tooltip"] = b.toolTip ?: @"";
            info[@"selected"] = @(b.isAccessibilitySelected);
            buttons[key] = info;
        }
        NSText *editor = c.query.currentEditor;
        BOOL editing = [editor isKindOfClass:NSTextView.class] && c.window.firstResponder == editor;
        NSDictionary *search = @{
            @"material":NSStringFromClass(c.searchGlass.class), @"frame":MWRect(c.searchSlot),
            @"focused":@(editing), @"window_key":@(c.window.isKeyWindow),
            @"query":c.query.stringValue, @"type":c.kind.titleOfSelectedItem ?: @"",
            @"country":c.country.titleOfSelectedItem ?: @"", @"enabled":@(c.submit.enabled),
            @"controls":@{@"query":MWControlInfo(c.query, c.query.placeholderString),
                          @"type":MWControlInfo(c.kind, c.kind.titleOfSelectedItem),
                          @"country":MWControlInfo(c.country, c.country.titleOfSelectedItem),
                          @"search":MWControlInfo(c.submit, c.submit.title)}
        };
        NSDictionary *snapshot = @{
            @"window_number":@(c.window.windowNumber), @"material":NSStringFromClass(c.sidebarGlass.class),
            @"dark":@(MWDark(c.window)), @"reduced_transparency":@(NSWorkspace.sharedWorkspace.accessibilityDisplayShouldReduceTransparency),
            @"increased_contrast":@(mw_glass_contrast(handle) != 0), @"selected":c.selected ?: @"",
            @"frame":MWRect(c.sidebarSlot), @"service":c.serviceBadge.label.stringValue,
            @"service_badge":MWBadgeInfo(c.serviceBadge),
            @"update_visible":@(!c.buttons[@"update"].isHiddenOrHasHiddenAncestor),
            @"buttons":buttons, @"search":search, @"queue":MWQueueInfo(c)
        };
        NSMutableData *json = [[NSJSONSerialization dataWithJSONObject:snapshot options:0 error:NULL] mutableCopy];
        if (!json) return "{}";
        [json appendBytes:"" length:1];
        c.jsonBuffer = json;
        return c.jsonBuffer.bytes;
    }
}

int mw_glass_capture(void *handle, const char *path) {
    MWChrome *c = (__bridge MWChrome *)handle;
    NSView *view = c.window.contentView;
    if (!view || !NSThread.isMainThread || !path || !path[0]) return 0;
    @autoreleasepool {
        [c.window displayIfNeeded];
        [view layoutSubtreeIfNeeded];
        NSBitmapImageRep *rep = [view bitmapImageRepForCachingDisplayInRect:view.bounds];
        if (!rep) return 0;
        [view cacheDisplayInRect:view.bounds toBitmapImageRep:rep];
        NSData *png = [rep representationUsingType:NSBitmapImageFileTypePNG properties:@{}];
        return [png writeToFile:MWText(path) options:NSDataWritingAtomic error:NULL];
    }
}

void mw_glass_detach(void *handle) {
    if (!handle || !NSThread.isMainThread) return;
    MWChrome *c = CFBridgingRelease(handle);
    c.events = nil;
    [NSWorkspace.sharedWorkspace.notificationCenter removeObserver:c];
    if (c.contentClickMonitor) [NSEvent removeMonitor:c.contentClickMonitor];
    if (c.query.currentEditor) [c.window makeFirstResponder:c.window.contentView];
    c.query.delegate = nil;
    c.queueSegments.target = nil;
    for (NSButton *button in c.queueButtons.allValues) button.target = nil;
    for (NSView *group in c.queueGroups) [group removeFromSuperview];
    [c.taskTableScroll removeFromSuperview];
    [c.linksScroll removeFromSuperview];
    [c.searchGlass removeFromSuperview];
    [c.sidebarGlass removeFromSuperview];
}

// Exercise the same window minimise action and reopen AppleEvent that the Dock uses.
// These probes run only in the installed-app GUI acceptance check.
void mw_glass_present(void *handle, int tkModal) {
    MWChrome *chrome = (__bridge MWChrome *)handle;
    NSWindow *window = chrome.window;
    if (!NSThread.isMainThread || !window) return;
    if (NSApp.hidden) [NSApp unhide:nil];
    if (@available(macOS 14.0, *)) { [NSApp activate]; }
    else { [NSApp activateIgnoringOtherApps:YES]; }
    if (window.miniaturized) [window deminiaturize:nil];
    if (!tkModal) [(window.attachedSheet ?: window) makeKeyAndOrderFront:nil];
}

const char *mw_window_owners(void *handle) {
    MWChrome *c = (__bridge MWChrome *)handle;
    if (!c.window || !NSThread.isMainThread) return "[]";
    @autoreleasepool {
        NSString *inner = NSBundle.mainBundle.bundleURL.URLByResolvingSymlinksInPath.path;
        NSString *launcher = NSProcessInfo.processInfo.environment[@"MUSIC_WORKBENCH_LAUNCHER"];
        NSString *outer = launcher.stringByDeletingLastPathComponent.stringByDeletingLastPathComponent.stringByDeletingLastPathComponent.stringByResolvingSymlinksInPath;
        NSArray *windows = CFBridgingRelease(CGWindowListCopyWindowInfo(kCGWindowListOptionOnScreenOnly, kCGNullWindowID));
        NSMutableArray *owners = [NSMutableArray new];
        for (NSDictionary *row in windows) {
            if ([row[(__bridge NSString *)kCGWindowLayer] integerValue] != 0) continue;
            NSNumber *pid = row[(__bridge NSString *)kCGWindowOwnerPID];
            NSNumber *number = row[(__bridge NSString *)kCGWindowNumber];
            if (pid.intValue != NSProcessInfo.processInfo.processIdentifier) {
                NSRunningApplication *app = [NSRunningApplication runningApplicationWithProcessIdentifier:pid.intValue];
                NSString *path = app.bundleURL.URLByResolvingSymlinksInPath.path;
                if (![path isEqual:inner] && ![path isEqual:outer]) continue;
            }
            [owners addObject:@{@"owner_pid":pid, @"window_number":number}];
        }
        NSMutableData *json = [[NSJSONSerialization dataWithJSONObject:owners options:0 error:NULL] mutableCopy];
        [json appendBytes:"" length:1];
        c.jsonBuffer = json;
        return c.jsonBuffer.bytes;
    }
}

int mw_window_probe(void *handle, const char *action) {
    MWChrome *chrome = (__bridge MWChrome *)handle;
    NSWindow *window = chrome.window;
    if (!NSThread.isMainThread || !window) return 0;
    NSString *key = MWText(action);
    if ([key isEqual:@"minimise"]) {
        [window performMiniaturize:nil];
        return 1;
    }
    if ([key isEqual:@"reopen"]) {
        NSAppleEventDescriptor *event = [NSAppleEventDescriptor appleEventWithEventClass:'aevt' eventID:'rapp'
            targetDescriptor:[NSAppleEventDescriptor descriptorWithProcessIdentifier:NSProcessInfo.processInfo.processIdentifier]
            returnID:-1 transactionID:0];
        NSError *error = nil;
        [event sendEventWithOptions:NSAppleEventSendNoReply timeout:5 error:&error];
        return event != nil && !error;
    }
    if ([key isEqual:@"minimised"]) return window.miniaturized;
    if ([key isEqual:@"visible"]) return window.visible && !window.miniaturized && !NSApp.hidden;
    if ([key isEqual:@"windowNumber"]) return (int)window.windowNumber;
    return 0;
}

// Built in the same translation unit so the table shares the existing window and action bridge.
static NSArray<NSNumber *> *MWArtworkPixels(NSImage *image) {
    NSInteger width = 0, height = 0;
    for (NSImageRep *rep in image.representations) {
        if (rep.pixelsWide > width && rep.pixelsHigh > 0) {
            width = rep.pixelsWide;
            height = rep.pixelsHigh;
        }
    }
    return @[@(width), @(height)];
}
#import "native_tables.m"
#import "native_links.m"
#import "native_discover.m"
#import "native_tags.m"
#import "native_forms.m"
#import "native_library.m"
