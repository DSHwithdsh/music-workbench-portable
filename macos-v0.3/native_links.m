// Native, plain multiline entry for the queue's existing link model.
static NSString *const MWLinkHint = @"粘贴 Apple Music 链接，每行一个";

@class MWLinksHost;
@interface MWLinksText : NSTextView
@property (weak) MWLinksHost *owner;
@end

@interface MWLinksScroll : NSScrollView
@end

@interface MWLinksHost : NSObject <NSTextViewDelegate>
@property (weak) MWChrome *chrome;
@property (strong) MWLinksScroll *scroll;
@property (strong) MWLinksText *editor;
@property (strong) NSUndoManager *editUndo;
@property (copy) NSString *published;
@property (strong) NSData *valueData, *snapshotData;
@property NSRect slot;
@property CGFloat rootWidth, rootHeight;
@property BOOL applying;
- (instancetype)initWithChrome:(MWChrome *)chrome;
- (void)publish;
- (void)resizeEditor;
- (void)appearanceChanged:(NSNotification *)notification;
@end

@implementation MWLinksScroll
- (void)drawRect:(NSRect)dirty {
    [super drawRect:dirty];
    BOOL focused = self.window.isKeyWindow && self.window.firstResponder == self.documentView;
    NSRect bounds = NSInsetRect(self.bounds, 1, 1);
    NSBezierPath *outline = [NSBezierPath bezierPathWithRoundedRect:bounds xRadius:8 yRadius:8];
    [NSColor.textBackgroundColor setFill];
    [outline fill];
    NSColor *color = focused ? NSColor.keyboardFocusIndicatorColor : NSColor.separatorColor;
    if (!focused && NSWorkspace.sharedWorkspace.accessibilityDisplayShouldIncreaseContrast) color = NSColor.secondaryLabelColor;
    [color setStroke];
    outline.lineWidth = focused ? 2 : 1;
    [outline stroke];
}
@end

@implementation MWLinksText
- (void)drawRect:(NSRect)dirty {
    [super drawRect:dirty];
    if (self.string.length || self.hasMarkedText) return;
    // Hint text is drawn outside text storage, selection, pasteboard and undo.
    NSPoint origin = self.textContainerOrigin;
    origin.x += self.textContainer.lineFragmentPadding;
    NSRect frame = NSMakeRect(origin.x, origin.y, MAX(0, NSWidth(self.bounds) - origin.x - 8), 23);
    [MWLinkHint drawWithRect:frame options:NSStringDrawingTruncatesLastVisibleLine | NSStringDrawingUsesLineFragmentOrigin
                 attributes:@{NSFontAttributeName:self.font, NSForegroundColorAttributeName:NSColor.placeholderTextColor}
                    context:nil];
}
- (void)mouseDown:(NSEvent *)event {
    if (self.window.firstResponder != self) [self.owner.chrome emit:@"linksEditing"];
    [super mouseDown:event];
}
- (BOOL)becomeFirstResponder {
    BOOL accepted = [super becomeFirstResponder];
    self.enclosingScrollView.needsDisplay = YES;
    return accepted;
}
- (BOOL)resignFirstResponder {
    BOOL accepted = [super resignFirstResponder];
    self.enclosingScrollView.needsDisplay = YES;
    if (accepted) [self.owner publish];
    return accepted;
}
- (void)unmarkText {
    [super unmarkText];
    [self.owner publish];
}
- (void)insertText:(id)text replacementRange:(NSRange)range {
    [super insertText:text replacementRange:range];
    [self.owner publish];
}
@end

@implementation MWLinksHost
- (instancetype)initWithChrome:(MWChrome *)chrome {
    if (!(self = [super init])) return nil;
    _chrome = chrome;
    _published = @"";
    _editUndo = [NSUndoManager new];
    _scroll = [[MWLinksScroll alloc] initWithFrame:NSZeroRect];
    _scroll.hidden = YES;
    _scroll.borderType = NSNoBorder;
    _scroll.drawsBackground = NO;
    _scroll.contentView.drawsBackground = NO;
    _scroll.focusRingType = NSFocusRingTypeNone;
    _scroll.hasVerticalScroller = YES;
    _scroll.hasHorizontalScroller = NO;
    _scroll.autohidesScrollers = YES;
    _editor = [[MWLinksText alloc] initWithFrame:NSMakeRect(0, 0, 260, 52)];
    _editor.owner = self;
    _editor.delegate = self;
    _editor.richText = NO;
    _editor.importsGraphics = NO;
    _editor.editable = YES;
    _editor.selectable = YES;
    _editor.allowsUndo = YES;
    _editor.automaticLinkDetectionEnabled = NO;
    _editor.automaticDataDetectionEnabled = NO;
    _editor.automaticDashSubstitutionEnabled = NO;
    _editor.automaticQuoteSubstitutionEnabled = NO;
    _editor.automaticTextReplacementEnabled = NO;
    _editor.automaticSpellingCorrectionEnabled = NO;
    _editor.continuousSpellCheckingEnabled = NO;
    _editor.grammarCheckingEnabled = NO;
    _editor.smartInsertDeleteEnabled = NO;
    _editor.font = [NSFont systemFontOfSize:14];
    _editor.textColor = NSColor.textColor;
    _editor.insertionPointColor = NSColor.textColor;
    _editor.drawsBackground = NO;
    _editor.focusRingType = NSFocusRingTypeNone;
    _editor.verticallyResizable = YES;
    _editor.horizontallyResizable = NO;
    _editor.autoresizingMask = NSViewWidthSizable;
    _editor.maxSize = NSMakeSize(CGFLOAT_MAX, CGFLOAT_MAX);
    _editor.textContainerInset = NSMakeSize(11, 8);
    _editor.textContainer.lineFragmentPadding = 0;
    _editor.textContainer.containerSize = NSMakeSize(238, CGFLOAT_MAX);
    _editor.textContainer.widthTracksTextView = YES;
    _editor.textContainer.heightTracksTextView = NO;
    [_editor setAccessibilityLabel:@"Apple Music 下载链接"];
    [_editor setAccessibilityHelp:MWLinkHint];
    _scroll.documentView = _editor;
    [chrome.window.contentView addSubview:_scroll positioned:NSWindowAbove relativeTo:nil];
    chrome.linksScroll = _scroll;
    NSNotificationCenter *center = NSNotificationCenter.defaultCenter;
    [center addObserver:self selector:@selector(appearanceChanged:) name:NSWindowDidBecomeKeyNotification object:chrome.window];
    [center addObserver:self selector:@selector(appearanceChanged:) name:NSWindowDidResignKeyNotification object:chrome.window];
    return self;
}
- (void)appearanceChanged:(NSNotification *)notification { self.scroll.needsDisplay = YES; }
- (NSUndoManager *)undoManagerForTextView:(NSTextView *)view { return self.editUndo; }
- (void)textDidChange:(NSNotification *)notification { [self publish]; }
- (void)publish {
    self.editor.needsDisplay = YES;
    if (self.applying || self.editor.hasMarkedText || [self.published isEqualToString:self.editor.string]) return;
    self.published = self.editor.string;
    [self resizeEditor];
    if (self.chrome.window.firstResponder == self.editor) [self.editor scrollRangeToVisible:self.editor.selectedRange];
    [self.chrome emit:@"linksChanged"];
}
- (void)resizeEditor {
    NSSize viewport = self.scroll.contentSize;
    if (viewport.width < 1 || viewport.height < 1) return;
    self.editor.minSize = NSMakeSize(0, viewport.height);
    if (fabs(NSWidth(self.editor.frame) - viewport.width) > .1)
        [self.editor setFrameSize:NSMakeSize(viewport.width, MAX(viewport.height, NSHeight(self.editor.frame)))];
    NSLayoutManager *layout = self.editor.layoutManager;
    [layout ensureLayoutForTextContainer:self.editor.textContainer];
    CGFloat bottom = NSMaxY([layout usedRectForTextContainer:self.editor.textContainer]);
    if (layout.extraLineFragmentTextContainer == self.editor.textContainer)
        bottom = MAX(bottom, NSMaxY(layout.extraLineFragmentRect));
    CGFloat height = MAX(viewport.height, ceil(bottom + 2 * self.editor.textContainerInset.height));
    if (fabs(NSHeight(self.editor.frame) - height) > .1)
        [self.editor setFrameSize:NSMakeSize(viewport.width, height)];
}
@end

void *mw_links_attach(void *handle) {
    if (!handle || !NSThread.isMainThread) return NULL;
    MWChrome *chrome = (__bridge MWChrome *)handle;
    if (!chrome.window.contentView || chrome.linksScroll) return NULL;
    return (__bridge_retained void *)[[MWLinksHost alloc] initWithChrome:chrome];
}
void mw_links_layout(void *handle, double x, double y, double w, double h, double rootW, double rootH) {
    MWLinksHost *host = (__bridge MWLinksHost *)handle;
    if (!host || !NSThread.isMainThread || !host.chrome.window) return;
    BOOL shown = w > 0 && h > 0 && rootW > 0 && rootH > 0 && [host.chrome.selected isEqualToString:@"queue"];
    if (!shown && host.chrome.window.firstResponder == host.editor)
        [host.chrome.window makeFirstResponder:host.chrome.window.contentView];
    host.scroll.hidden = !shown;
    host.slot = shown ? NSMakeRect(x, y, w, h) : NSZeroRect;
    if (!shown) return;
    host.rootWidth = rootW;
    host.rootHeight = rootH;
    host.scroll.frame = MWParentFrame(host.chrome.window.contentView, host.slot, rootW, rootH);
    [host.scroll tile];
    [host resizeEditor];
}
void mw_links_set(void *handle, const char *utf8) {
    MWLinksHost *host = (__bridge MWLinksHost *)handle;
    if (!host || !NSThread.isMainThread) return;
    if (!utf8) return;
    NSString *value = [NSJSONSerialization JSONObjectWithData:[MWText(utf8) dataUsingEncoding:NSUTF8StringEncoding]
        options:NSJSONReadingFragmentsAllowed error:NULL];
    if (![value isKindOfClass:NSString.class]) return;
    if ([host.editor.string isEqualToString:value] || (host.editor.hasMarkedText && [host.published isEqualToString:value])) return;
    host.applying = YES;
    @try {
        NSRange range = host.editor.selectedRange;
        [host.editor breakUndoCoalescing];
        if (host.editor.hasMarkedText) [host.editor unmarkText];
        NSString *old = host.editor.string;
        BOOL appended = old.length && [value hasPrefix:old] && value.length > old.length;
        if (appended) {
            // Treat discovery-page additions as one native edit. Do not discard
            // the user's earlier typing history just because the model grew.
            [host.editor insertText:[value substringFromIndex:old.length]
                   replacementRange:NSMakeRange(old.length, 0)];
            [host.editor breakUndoCoalescing];
        } else {
            host.editor.string = value;
            [host.editUndo removeAllActions];
        }
        host.published = value;
        NSUInteger pos = MIN(range.location, value.length);
        host.editor.selectedRange = NSMakeRange(pos, MIN(range.length, value.length - pos));
        [host resizeEditor];
        host.editor.needsDisplay = YES;
    } @finally { host.applying = NO; }
}
static NSData *MWLinksJSON(id object) {
    NSMutableData *data = [[NSJSONSerialization dataWithJSONObject:object options:NSJSONWritingFragmentsAllowed error:NULL] mutableCopy];
    [data appendBytes:"" length:1];
    return data;
}
const char *mw_links_value(void *handle) {
    MWLinksHost *host = (__bridge MWLinksHost *)handle;
    if (!host || !NSThread.isMainThread) return "\"\"";
    host.valueData = MWLinksJSON(host.editor.string);
    return host.valueData.bytes;
}
static NSRect MWLinksRootRect(MWLinksHost *host, NSRect rect) {
    NSView *root = host.chrome.window.contentView;
    if (!root || NSIsEmptyRect(root.bounds)) return NSZeroRect;
    NSRect r = [host.editor convertRect:rect toView:root];
    CGFloat sx = host.rootWidth / NSWidth(root.bounds), sy = host.rootHeight / NSHeight(root.bounds);
    CGFloat y = root.isFlipped ? NSMinY(r) - NSMinY(root.bounds) : NSMaxY(root.bounds) - NSMaxY(r);
    return NSMakeRect((NSMinX(r) - NSMinX(root.bounds)) * sx, y * sy, NSWidth(r) * sx, NSHeight(r) * sy);
}
const char *mw_links_snapshot(void *handle) {
    MWLinksHost *host = (__bridge MWLinksHost *)handle;
    if (!host || !NSThread.isMainThread || !host.chrome.window) return "{}";
    @autoreleasepool {
        MWLinksText *editor = host.editor;
        MWLinksScroll *scroll = host.scroll;
        NSView *root = host.chrome.window.contentView;
        NSRect viewport = scroll.contentView.bounds;
        NSPoint center = NSMakePoint(NSMidX(viewport), NSMidY(viewport));
        NSView *hit = [root hitTest:[scroll.contentView convertPoint:center toView:root.superview]];
        BOOL visible = !scroll.isHiddenOrHasHiddenAncestor;
        NSRange selected = editor.selectedRange;
        CGFloat range = MAX(0, NSHeight(editor.bounds) - NSHeight(viewport));
        NSPoint origin = editor.textContainerOrigin;
        NSRect first = MWLinksRootRect(host, NSMakeRect(origin.x + editor.textContainer.lineFragmentPadding, origin.y, 0, 0));
        NSLayoutManager *layout = editor.layoutManager;
        [layout ensureLayoutForTextContainer:editor.textContainer];
        NSMutableArray *lines = [NSMutableArray array];
        for (NSUInteger i = 0; i < layout.numberOfGlyphs && lines.count < 3;) {
            NSRange glyphs;
            NSRect line = [layout lineFragmentUsedRectForGlyphAtIndex:i effectiveRange:&glyphs];
            line.origin.x += origin.x;
            line.origin.y += origin.y;
            [lines addObject:MWRect(MWLinksRootRect(host, line))];
            if (!glyphs.length) break;
            i = NSMaxRange(glyphs);
        }
        CGFloat lineHeight = [layout defaultLineHeightForFont:editor.font] * host.rootHeight / MAX(1, NSHeight(root.bounds));
        NSDictionary *data = @{
            @"class":([editor isKindOfClass:NSTextView.class] ? @"NSTextView" : @""),
            @"scroll_class":([scroll isKindOfClass:NSScrollView.class] ? @"NSScrollView" : @""),
            @"visible":@(visible), @"hit_test":@(visible && (hit == editor || [hit isDescendantOf:editor])),
            @"frame":MWRect(host.slot), @"text":editor.string, @"placeholder":MWLinkHint,
            @"placeholder_visible":@(visible && !editor.string.length && !editor.hasMarkedText),
            @"focused":@(host.chrome.window.firstResponder == editor), @"editable":@(editor.editable), @"rich_text":@(editor.richText),
            @"marked":@(editor.hasMarkedText), @"wraps":@(editor.textContainer.widthTracksTextView && !editor.horizontallyResizable),
            @"automatic_link_detection":@(editor.automaticLinkDetectionEnabled), @"allows_undo":@(editor.allowsUndo),
            @"vertical_scroller":@(scroll.hasVerticalScroller), @"horizontal_scroller":@(scroll.hasHorizontalScroller),
            @"autohides_scrollers":@(scroll.autohidesScrollers), @"overflow":@(range > 1),
            @"scroll_range":@(range), @"scroll_offset":@(viewport.origin.y),
            @"scroller_visible":@(visible && range > 1 && !scroll.verticalScroller.isHiddenOrHasHiddenAncestor),
            @"border":scroll.borderType == NSNoBorder ? @"none" : @"bordered",
            @"accessibility_label":editor.accessibilityLabel ?: @"", @"selected_range":@[@(selected.location), @(selected.length)],
            @"text_origin":@[@(first.origin.x), @(first.origin.y)], @"line_height":@(lineHeight), @"line_frames":lines};
        host.snapshotData = MWLinksJSON(data);
        return host.snapshotData.bytes;
    }
}
int mw_links_press(void *handle, const char *action, const char *param) {
    MWLinksHost *host = (__bridge MWLinksHost *)handle;
    if (!host || !NSThread.isMainThread || host.scroll.isHiddenOrHasHiddenAncestor ||
        !host.chrome.window || host.chrome.window.attachedSheet) return 0;
    @autoreleasepool {
        NSString *key = MWText(action);
        MWLinksText *editor = host.editor;
        if (host.chrome.window.firstResponder != editor) {
            [host.chrome emit:@"linksEditing"];
            if (![host.chrome.window makeFirstResponder:editor]) return 0;
        }
        if ([key isEqualToString:@"focus"]) return 1;
        if ([key isEqualToString:@"selectAll"]) [editor selectAll:nil];
        else if ([key isEqualToString:@"insert"]) [editor insertText:MWText(param) replacementRange:editor.selectedRange];
        else if ([key isEqualToString:@"deleteBackward"]) [editor deleteBackward:nil];
        else if ([key isEqualToString:@"paste"]) {
            if (!param || !param[0]) [editor paste:nil];
            else {
                // The same AppKit plain-text import path, without touching the user's pasteboard during acceptance.
                NSPasteboard *fixture = [NSPasteboard pasteboardWithUniqueName];
                @try {
                    [fixture declareTypes:@[NSPasteboardTypeString] owner:nil];
                    if (![fixture setString:MWText(param) forType:NSPasteboardTypeString] ||
                        ![editor readSelectionFromPasteboard:fixture type:NSPasteboardTypeString]) return 0;
                } @finally { [fixture releaseGlobally]; }
            }
        } else if ([key isEqualToString:@"undo"]) {
            [editor breakUndoCoalescing];
            if (!host.editUndo.canUndo) return 0;
            [host.editUndo undo];
        } else if ([key isEqualToString:@"redo"]) {
            if (!host.editUndo.canRedo) return 0;
            [host.editUndo redo];
        } else if ([key isEqualToString:@"copy"]) [editor copy:nil];
        else if ([key isEqualToString:@"cut"]) [editor cut:nil];
        else return 0;
        [host publish];
        return 1;
    }
}
void mw_links_detach(void *handle) {
    if (!handle || !NSThread.isMainThread) return;
    MWLinksHost *host = CFBridgingRelease(handle);
    host.applying = YES;
    [NSNotificationCenter.defaultCenter removeObserver:host];
    if (host.chrome.window.firstResponder == host.editor) [host.chrome.window makeFirstResponder:host.chrome.window.contentView];
    host.editor.delegate = nil;
    host.editor.owner = nil;
    [host.editUndo removeAllActions];
    [host.scroll removeFromSuperview];
    host.chrome.linksScroll = nil;
}


