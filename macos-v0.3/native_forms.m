// Settings and conversion use the same AppKit form controls and table renderer as the tag studio.
@interface MWTagSurface (MWFormControls)
- (NSView *)make:(NSDictionary *)item;
- (void)changed:(NSControl *)sender;
@end

@interface MWFormSurface : MWTagSurface
@property (copy) NSString *pageName;
@property (strong) NSAlert *presetSheet;
@property (strong) NSData *snapshotStorage;
@end

@implementation MWFormSurface
- (void)emit:(NSString *)type key:(NSString *)key value:(id)value focus:(NSString *)focus {
    if (self.applying || !key.length) return;
    NSMutableDictionary *event = [@{@"page":self.pageName, @"type":type, @"key":key} mutableCopy];
    if (value) event[@"value"] = value;
    NSData *json = [NSJSONSerialization dataWithJSONObject:event options:0 error:NULL];
    if (json) [self.chrome emit:[@"formsEvent:" stringByAppendingString:[[NSString alloc] initWithData:json encoding:NSUTF8StringEncoding]]];
}
- (NSView *)make:(NSDictionary *)item {
    NSString *kind = item[@"kind"], *key = item[@"id"], *title = item[@"title"];
    NSControl *control = nil;
    if ([kind isEqualToString:@"stepper"]) {
        NSStepper *step = [NSStepper new];
        step.minValue = 1; step.maxValue = 10; step.increment = 1; step.valueWraps = NO;
        step.target = self; step.action = @selector(stepped:); control = step;
    } else if ([kind isEqualToString:@"section"]) {
        control = MWLabel(title, 15, NSFontWeightSemibold, NSColor.labelColor);
    } else if ([kind isEqualToString:@"pageTitle"]) {
        NSImageView *icon = [NSImageView imageViewWithImage:[NSImage imageWithSystemSymbolName:item[@"symbol"] accessibilityDescription:nil]];
        icon.symbolConfiguration = [NSImageSymbolConfiguration configurationWithPointSize:19 weight:NSFontWeightSemibold];
        icon.contentTintColor = NSColor.controlAccentColor;
        NSTextField *label = MWLabel(title, 25, NSFontWeightBold, NSColor.labelColor);
        NSStackView *row = [NSStackView stackViewWithViews:@[icon,label]];
        row.orientation = NSUserInterfaceLayoutOrientationHorizontal;
        row.alignment = NSLayoutAttributeCenterY;
        row.distribution = NSStackViewDistributionGravityAreas; row.spacing = 7;
        self.controls[key] = label;
        return row;
    } else {
        NSView *view = [super make:item];
        if (item[@"symbol"] && [view isKindOfClass:NSButton.class]) {
            NSButton *button = (NSButton *)view;
            button.image = [NSImage imageWithSystemSymbolName:item[@"symbol"] accessibilityDescription:nil];
            button.imagePosition = NSImageLeading; button.imageScaling = NSImageScaleProportionallyDown;
        }
        if ([item[@"accent"] boolValue]) [(NSButton *)view setBezelColor:NSColor.controlAccentColor];
        if ([item[@"readOnly"] boolValue] && [view isKindOfClass:NSTextField.class]) {
            NSTextField *field = (NSTextField *)view;
            field.editable = NO; field.selectable = YES;
        }
        return view;
    }
    control.identifier = key;
    [control setAccessibilityLabel:title];
    if (key.length) self.controls[key] = control;
    return control;
}
- (void)stepped:(NSStepper *)sender {
    [self emit:@"edit" key:sender.identifier value:@(sender.integerValue) focus:nil];
}
- (void)apply:(NSDictionary *)payload {
    self.applying = YES;
    for (NSString *key in payload[@"choices"]) {
        NSPopUpButton *pop = (NSPopUpButton *)self.controls[key];
        NSArray *choices = payload[@"choices"][key];
        if (![pop.itemTitles isEqualToArray:choices]) { [pop removeAllItems]; [pop addItemsWithTitles:choices]; }
    }
    for (NSString *key in payload[@"titles"]) {
        NSButton *b = (NSButton *)self.controls[key]; b.title = payload[@"titles"][key];
    }
    for (NSString *key in payload[@"values"]) {
        NSStepper *step = (NSStepper *)self.controls[key];
        if ([step isKindOfClass:NSStepper.class]) step.integerValue = [payload[@"values"][key] integerValue];
    }
    [super apply:payload];
    [self relayout];
}
- (BOOL)press:(NSDictionary *)event {
    NSControl *control = (NSControl *)self.controls[event[@"key"]];
    if (!control || self.outer.hidden || control.hiddenOrHasHiddenAncestor) return NO;
    if ([control isKindOfClass:NSControl.class] && !control.enabled) return NO;
    if ([control isKindOfClass:NSStepper.class] && [event[@"type"] isEqual:@"edit"]) {
        control.integerValue = [event[@"value"] integerValue]; [self stepped:(NSStepper *)control]; return YES;
    }
    return [super press:event];
}
@end

void *mw_forms_attach(void *handle, const char *spec) {
    MWChrome *chrome = (__bridge MWChrome *)handle;
    NSDictionary *options = MWTableJSON(spec);
    if (!chrome.window || ![options[@"rows"] isKindOfClass:NSArray.class]) return NULL;
    MWFormSurface *form = [[MWFormSurface alloc] initWithChrome:chrome rows:options[@"rows"] serial:0];
    form.pageName = options[@"page"];
    form.outer.drawsBackground = YES; form.outer.backgroundColor = NSColor.windowBackgroundColor;
    form.outer.hidden = YES;
    [chrome.window.contentView addSubview:form.outer positioned:NSWindowAbove relativeTo:nil];
    return (__bridge_retained void *)form;
}
void mw_forms_layout(void *h, double x,double y,double w,double height,double rw,double rh) {
    MWFormSurface *form = (__bridge MWFormSurface *)h;
    BOOL visible = rw>0 && rh>0 && w>1 && height>1;
    if (!visible && !form.outer.hidden) {
        // Commit any marked editing before the page gives up first responder.
        NSWindow *window = form.chrome.window;
        NSView *editor = [window.firstResponder isKindOfClass:NSView.class] ? (NSView *)window.firstResponder : nil;
        if ([editor isDescendantOf:form.outer]) [window makeFirstResponder:nil];
    }
    form.outer.hidden = !visible;
    if (visible) {
        form.outer.frame = MWParentFrame(form.chrome.window.contentView,NSMakeRect(x,y,w,height),rw,rh);
        [form relayout];
    }
}
void mw_forms_state(void *h,const char *json) { [(__bridge MWFormSurface *)h apply:MWTableJSON(json)]; }
int mw_forms_press(void *h,const char *json) { return [(__bridge MWFormSurface *)h press:MWTableJSON(json)] ? 1 : 0; }
const char *mw_forms_snapshot(void *h) {
    MWFormSurface *form = (__bridge MWFormSurface *)h;
    NSMutableDictionary *result = [form.snapshot mutableCopy];
    result[@"presetSheet"] = @(form.presetSheet != nil);
    NSMutableData *data = [[NSJSONSerialization dataWithJSONObject:result options:0 error:NULL] mutableCopy];
    char zero = 0; [data appendBytes:&zero length:1]; form.snapshotStorage = data;
    return form.snapshotStorage.bytes;
}
void mw_forms_preset(void *h,const char *json) {
    MWFormSurface *form = (__bridge MWFormSurface *)h;
    NSDictionary *spec = MWTableJSON(json);
    if (form.presetSheet || !form.chrome.window) return;
    NSAlert *alert = [NSAlert new]; form.presetSheet = alert;
    alert.messageText = @"保存为自定义预设"; alert.informativeText = @"同时保存当前 DSP 设置。";
    [alert addButtonWithTitle:@"保存"]; [alert addButtonWithTitle:@"取消"];
    NSTextField *name = [NSTextField new]; name.placeholderString = @"预设名称";
    [name setAccessibilityLabel:@"预设名称"];
    NSView *accessory = [[NSView alloc] initWithFrame:NSMakeRect(0,0,290,spec[@"field"] ? 68 : 28)];
    name.frame = NSMakeRect(0,accessory.bounds.size.height-26,290,24); [accessory addSubview:name];
    NSControl *quality = nil;
    if (spec[@"field"]) {
        NSTextField *label = [NSTextField labelWithString:spec[@"label"]]; label.frame = NSMakeRect(0,6,115,20);
        [accessory addSubview:label];
        if ([spec[@"options"] count]) {
            NSPopUpButton *pop = [[NSPopUpButton alloc] initWithFrame:NSMakeRect(115,3,170,25) pullsDown:NO];
            [pop addItemsWithTitles:spec[@"options"]]; [pop selectItemWithTitle:spec[@"value"]]; quality = pop;
        } else {
            NSTextField *number = [[NSTextField alloc] initWithFrame:NSMakeRect(115,3,170,24)];
            number.stringValue = spec[@"value"]; quality = number;
        }
        [quality setAccessibilityLabel:spec[@"label"]]; [accessory addSubview:quality];
    }
    alert.accessoryView = accessory; alert.window.initialFirstResponder = name;
    [alert beginSheetModalForWindow:form.chrome.window completionHandler:^(NSModalResponse result) {
        form.presetSheet = nil;
        if (result != NSAlertFirstButtonReturn) return;
        NSString *value = [quality isKindOfClass:NSPopUpButton.class] ? [(NSPopUpButton *)quality titleOfSelectedItem] : quality.stringValue;
        [form emit:@"action" key:@"commitPreset" value:@{@"name":name.stringValue, @"quality":value ?: @""} focus:nil];
    }];
}
void mw_forms_detach(void *h) {
    MWFormSurface *form = (__bridge_transfer MWFormSurface *)h;
    if (form.presetSheet) [form.chrome.window endSheet:form.presetSheet.window returnCode:NSAlertSecondButtonReturn];
    [form.outer removeFromSuperview];
}
