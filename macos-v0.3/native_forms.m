// Settings and conversion use the same AppKit form controls and table renderer as the tag studio.
@interface MWTagSurface (MWFormControls)
- (NSView *)make:(NSDictionary *)item;
- (void)changed:(NSControl *)sender;
@end

@interface MWFormSurface : MWTagSurface
@property (copy) NSString *pageName;
@property (strong) NSAlert *presetSheet;
@property (strong) NSNumber *presetSerial;
@property (weak) NSTextField *presetName, *presetError;
@property (weak) NSControl *presetQuality;
@property (strong) NSMutableSet<NSString *> *checkedFields;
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
            field.editable = NO; field.selectable = YES; field.bezeled = NO;
            field.drawsBackground = NO; field.textColor = NSColor.secondaryLabelColor;
        }
        return view;
    }
    control.identifier = key;
    [control setAccessibilityLabel:title];
    if (key.length) self.controls[key] = control;
    return control;
}
- (void)refreshErrors {
    NSMutableArray *errors = [NSMutableArray array];
    for (NSString *key in @[@"workers", @"storefront", @"output"]) {
        if (![self.checkedFields containsObject:key]) continue;
        NSTextField *field = (NSTextField *)self.controls[key];
        NSString *value = field.stringValue, *error = nil;
        if ([key isEqual:@"workers"] && ![[NSPredicate predicateWithFormat:@"SELF MATCHES %@", @"([1-9]|10)"] evaluateWithObject:value]) error = @"并行曲目数：请输入 1–10 的整数。";
        if ([key isEqual:@"storefront"] && ![[NSPredicate predicateWithFormat:@"SELF MATCHES %@", @"[a-z]{2}"] evaluateWithObject:value]) error = @"商店地区：请输入两个小写字母，例如 cn。";
        if ([key isEqual:@"output"] && !value.isAbsolutePath) error = @"音乐库位置：请选择绝对路径。";
        field.toolTip = error; field.textColor = error ? NSColor.systemRedColor : NSColor.textColor;
        [field setAccessibilityHelp:error];
        if (error) [errors addObject:error];
    }
    NSTextField *label = (NSTextField *)self.controls[@"fieldError"];
    label.stringValue = [errors componentsJoinedByString:@"  "]; label.toolTip = label.stringValue;
    label.textColor = NSColor.systemRedColor;
}
- (void)controlTextDidEndEditing:(NSNotification *)note {
    [super controlTextDidEndEditing:note];
    NSString *key = [(NSControl *)note.object identifier];
    if (key && [self.pageName isEqual:@"settings"]) {
        if (!self.checkedFields) self.checkedFields = [NSMutableSet set];
        [self.checkedFields addObject:key]; [self refreshErrors];
    }
}
- (void)submitPreset:(NSButton *)sender {
    if (!self.presetSheet || !sender.enabled) return;
    sender.enabled = NO;
    self.presetSheet.buttons.lastObject.enabled = NO; // Wait for the Python acknowledgement.
    NSControl *quality = self.presetQuality;
    NSString *value = [quality isKindOfClass:NSPopUpButton.class] ? [(NSPopUpButton *)quality titleOfSelectedItem] : quality.stringValue;
    [self emit:@"action" key:@"commitPreset" value:@{@"name":self.presetName.stringValue, @"quality":value ?: @"", @"serial":self.presetSerial} focus:nil];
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
    if (self.checkedFields.count) [self refreshErrors];
    [self relayout];
}
- (BOOL)press:(NSDictionary *)event {
    // File URLs target the scroll surface, including when the folder text
    // field is disabled because the current selection contains files.
    if ([event[@"type"] isEqual:@"fileURLs"]) return [super press:event];
    NSControl *control = (NSControl *)self.controls[event[@"key"]];
    if (!control || self.outer.hidden || control.hiddenOrHasHiddenAncestor) return NO;
    if ([event[@"type"] isEqual:@"reveal"]) {
        [control scrollRectToVisible:NSInsetRect(control.bounds, 0, -140)];
        return NSIntersectsRect(control.visibleRect, control.bounds);
    }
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
    if ([form.pageName isEqual:@"convert"]) [form.outer allowFileURLs:@"convert"];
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
    if (spec[@"result"]) {
        if (!form.presetSheet || ![spec[@"serial"] isEqual:form.presetSerial]) return;
        if ([spec[@"result"] isEqual:@"ok"]) [form.chrome.window endSheet:form.presetSheet.window returnCode:NSAlertFirstButtonReturn];
        else {
            form.presetError.stringValue = spec[@"message"] ?: @"请检查名称和质量参数。";
            form.presetError.toolTip = form.presetError.stringValue;
            for (NSButton *button in form.presetSheet.buttons) button.enabled = YES;
            NSControl *field = [spec[@"field"] isEqual:@"quality"] && form.presetQuality ? form.presetQuality : form.presetName;
            [form.presetSheet.window makeFirstResponder:field];
        }
        return;
    }
    if (form.presetSheet || !form.chrome.window || !spec[@"serial"]) return;
    form.presetSerial = spec[@"serial"];
    NSAlert *alert = [NSAlert new]; form.presetSheet = alert;
    alert.messageText = @"保存为自定义预设"; alert.informativeText = @"同时保存当前 DSP 设置。";
    [alert addButtonWithTitle:@"保存"]; [alert addButtonWithTitle:@"取消"];
    NSTextField *name = [NSTextField new]; name.placeholderString = @"预设名称";
    [name setAccessibilityLabel:@"预设名称"];
    NSView *accessory = [[NSView alloc] initWithFrame:NSMakeRect(0,0,330,spec[@"field"] ? 105 : 68)];
    name.frame = NSMakeRect(0,accessory.bounds.size.height-26,290,24); [accessory addSubview:name];
    NSControl *quality = nil;
    if (spec[@"field"]) {
        NSTextField *label = [NSTextField labelWithString:spec[@"label"]]; label.frame = NSMakeRect(0,47,115,20);
        [accessory addSubview:label];
        if ([spec[@"options"] count]) {
            NSPopUpButton *pop = [[NSPopUpButton alloc] initWithFrame:NSMakeRect(115,44,170,25) pullsDown:NO];
            [pop addItemsWithTitles:spec[@"options"]]; [pop selectItemWithTitle:spec[@"value"]]; quality = pop;
        } else {
            NSTextField *number = [[NSTextField alloc] initWithFrame:NSMakeRect(115,44,170,24)];
            number.stringValue = spec[@"value"]; quality = number;
        }
        [quality setAccessibilityLabel:spec[@"label"]]; [accessory addSubview:quality];
    }
    NSTextField *error = [NSTextField wrappingLabelWithString:@""];
    error.textColor = NSColor.systemRedColor; error.frame = NSMakeRect(0,0,330,40);
    [accessory addSubview:error];
    form.presetName = name; form.presetQuality = quality; form.presetError = error;
    alert.accessoryView = accessory; alert.window.initialFirstResponder = name;
    [alert beginSheetModalForWindow:form.chrome.window completionHandler:^(NSModalResponse result) {
        if (result != NSAlertFirstButtonReturn && form.presetSerial)
            [form emit:@"action" key:@"cancelPreset" value:@{@"serial":form.presetSerial} focus:nil];
        form.presetSheet = nil; form.presetSerial = nil;
    }];
    // Do not use NSAlert's default save action: it dismisses drafts before
    // the existing Python preset validator can report duplicate names/bitrates.
    alert.buttons.firstObject.target = form;
    alert.buttons.firstObject.action = @selector(submitPreset:);
}
void mw_forms_detach(void *h) {
    MWFormSurface *form = (__bridge_transfer MWFormSurface *)h;
    if (form.presetSheet) [form.chrome.window endSheet:form.presetSheet.window returnCode:NSAlertSecondButtonReturn];
    [form.outer removeFromSuperview];
}
