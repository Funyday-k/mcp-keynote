// Experimental Keynote 16 adapter. Run in a separate, short-lived process.
// No Keynote process, pasteboard, UI scripting or Apple Events are involved.
#import <Cocoa/Cocoa.h>
#import <dlfcn.h>

@interface NSObject (EquationAdapter)
+ (id)equationWithString:(NSString *)source format:(int)format error:(NSError **)error;
+ (NSString *)equationSourceFromPDFData:(NSData *)data;
- (id)initWithFontName:(NSString *)name fontSize:(double)size fontColor:(id)color;
- (id)newLayout;
- (BOOL)layoutWithContext:(id)context;
- (double)depth;
- (NSData *)pdfDataWithLayout:(id)layout layoutContext:(id)context
                sourceString:(NSString *)source tightFit:(BOOL)tight;
@end

int main(int argc, char **argv) {
    @autoreleasepool {
        @try {
            if (argc != 2 || !dlopen(argv[1], RTLD_NOW)) return 1;
            Class equations = NSClassFromString(@"EQKitEquation");
            Class contexts = NSClassFromString(@"TSWPEquationLayoutContext");
            if (!equations || !contexts) return 1;
            NSData *input = [[NSFileHandle fileHandleWithStandardInput] readDataToEndOfFile];
            NSDictionary *args = [NSJSONSerialization JSONObjectWithData:input options:0 error:nil];
            NSString *source = args[@"source"];
            NSArray *rgba = args[@"rgba"];
            NSColor *color = [NSColor colorWithSRGBRed:[rgba[0] doubleValue]
                                                 green:[rgba[1] doubleValue]
                                                  blue:[rgba[2] doubleValue]
                                                 alpha:[rgba[3] doubleValue]];
            NSError *error = nil;
            id equation = [equations equationWithString:source
                                                format:[args[@"format"] intValue] error:&error];
            if (error || !equation) return 2;
            id context = [[contexts alloc] initWithFontName:args[@"font"]
                                                   fontSize:[args[@"size"] doubleValue]
                                                  fontColor:color];
            NSObject *layout = [equation newLayout];
            if (!layout || ![layout layoutWithContext:context]) return 3;
            NSData *pdf = [equation pdfDataWithLayout:layout layoutContext:context
                                         sourceString:source tightFit:YES];
            if (!pdf || ![[equations equationSourceFromPDFData:pdf] isEqualToString:source])
                return 4;
            CGDataProviderRef provider = CGDataProviderCreateWithCFData((__bridge CFDataRef)pdf);
            CGPDFDocumentRef document = CGPDFDocumentCreateWithProvider(provider);
            CGDataProviderRelease(provider);
            if (!document || CGPDFDocumentGetNumberOfPages(document) != 1) return 5;
            CGRect box = CGPDFPageGetBoxRect(CGPDFDocumentGetPage(document, 1), kCGPDFMediaBox);
            CGPDFDocumentRelease(document);
            if (![pdf writeToFile:@"output.pdf" atomically:YES]) return 6;
            printf("%.9g %.9g %.9g\n", box.size.width, box.size.height, [layout depth]);
            return 0;
        } @catch (NSException *exception) {
            return 7;
        }
    }
}
