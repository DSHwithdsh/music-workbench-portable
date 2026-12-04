#import <AppKit/AppKit.h>

// Return an owned PNG for the existing Tk content surface. AppKit resolves and
// draws the system symbol at runtime so the app need not ship symbol artwork.
void *mw_symbol_png(const char *name, int size, unsigned rgb, size_t *length) {
    @autoreleasepool {
        *length = 0;
        if (!name || size < 8 || size > 96) return NULL;
        NSImage *image = [NSImage imageWithSystemSymbolName:@(name) accessibilityDescription:nil];
        if (!image) return NULL;
        image = [image imageWithSymbolConfiguration:
                 [NSImageSymbolConfiguration configurationWithPointSize:size weight:NSFontWeightMedium]];
        if (image.size.width <= 0 || image.size.height <= 0) return NULL;
        // Two points of space after button icons separate the glyph from its label.
        NSBitmapImageRep *bitmap = [[NSBitmapImageRep alloc] initWithBitmapDataPlanes:NULL
            pixelsWide:size + 3 pixelsHigh:size bitsPerSample:8 samplesPerPixel:4
            hasAlpha:YES isPlanar:NO colorSpaceName:NSDeviceRGBColorSpace bytesPerRow:0 bitsPerPixel:0];
        if (!bitmap) return NULL;
        NSGraphicsContext *context = [NSGraphicsContext graphicsContextWithBitmapImageRep:bitmap];
        [NSGraphicsContext saveGraphicsState];
        [NSGraphicsContext setCurrentContext:context];
        CGFloat scale = MIN((CGFloat)size / image.size.width, (CGFloat)size / image.size.height);
        NSSize drawn = NSMakeSize(image.size.width * scale, image.size.height * scale);
        NSRect frame = NSMakeRect((size - drawn.width)/2, (size - drawn.height)/2, drawn.width, drawn.height);
        [image drawInRect:frame fromRect:NSZeroRect operation:NSCompositingOperationSourceOver fraction:1];
        [[NSColor colorWithSRGBRed:((rgb >> 16) & 255) / 255.0 green:((rgb >> 8) & 255) / 255.0
                             blue:(rgb & 255) / 255.0 alpha:1] setFill];
        NSRectFillUsingOperation(NSMakeRect(0, 0, size + 3, size), NSCompositingOperationSourceIn);
        [NSGraphicsContext restoreGraphicsState];
        NSData *png = [bitmap representationUsingType:NSBitmapImageFileTypePNG properties:@{}];
        if (!png.length) return NULL;
        void *bytes = malloc(png.length);
        if (!bytes) return NULL;
        memcpy(bytes, png.bytes, png.length);
        *length = png.length;
        return bytes;
    }
}

void mw_symbol_free(void *bytes) { free(bytes); }
