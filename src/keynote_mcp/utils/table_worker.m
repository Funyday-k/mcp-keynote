// Serialize complex table structures in a private, hidden Keynote instance.
// This helper accepts no original document URL, arbitrary selectors or scripts.
#import <Cocoa/Cocoa.h>
#import <ScriptingBridge/ScriptingBridge.h>

typedef NSAppleEventDescriptor AE;
static NSRunningApplication *instance;
static SBApplication *app;
static NSURL *staged;
static AE *doc;
static BOOL activated, owned;
static NSString *failure;
static NSDate *deadline;
static NSString *const bundle = @"com.apple.Keynote";

static void require(BOOL ok, NSString *message) {
    if (!ok) {
        failure = message;
        @throw [NSException exceptionWithName:@"TableError" reason:message userInfo:nil];
    }
}
static void pump(double seconds) {
    NSDate *end = [NSDate dateWithTimeIntervalSinceNow:seconds];
    while (end.timeIntervalSinceNow > 0)
        [NSRunLoop.currentRunLoop runMode:NSDefaultRunLoopMode beforeDate:end];
}
static void guard(void) {
    pump(.002);
    require(owned && !instance.terminated && !instance.active && instance.hidden && !activated,
            @"The private Keynote instance is no longer isolated.");
    require(deadline.timeIntervalSinceNow > 0, @"Table staging timed out.");
}
static AE *number(int n) { return [AE descriptorWithInt32:n]; }
static AE *spec(OSType cls, AE *container, OSType form, AE *value) {
    AE *r = [AE recordDescriptor];
    [r setDescriptor:[AE descriptorWithTypeCode:cls] forKeyword:'want'];
    [r setDescriptor:container ?: [AE nullDescriptor] forKeyword:'from'];
    [r setDescriptor:[AE descriptorWithEnumCode:form] forKeyword:'form'];
    [r setDescriptor:value forKeyword:'seld'];
    return [r coerceToDescriptorType:'obj '];
}
static AE *prop(AE *obj, OSType code) {
    return spec('prop', obj, 'prop', [AE descriptorWithTypeCode:code]);
}
static AE *event(OSType code, AE *obj, OSType key, AE *value) {
    require(owned && instance && !instance.terminated && !instance.active && instance.hidden,
            @"Private Keynote unavailable.");
    AE *event = [AE appleEventWithEventClass:(code == 'MRGE'   ? 'NMTb'
                                              : code == 'SpUm' ? 'NmTb'
                                                               : 'core')
                                     eventID:code
                            targetDescriptor:[AE descriptorWithProcessIdentifier:instance.processIdentifier]
                                    returnID:kAutoGenerateReturnID
                               transactionID:kAnyTransactionID];
    [event setParamDescriptor:obj forKeyword:keyDirectObject];
    if (value)
        [event setParamDescriptor:value forKeyword:key];
    NSError *error = nil;
    AE *reply = [event sendEventWithOptions:NSAppleEventSendWaitForReply | NSAppleEventSendNeverInteract |
                                            NSAppleEventSendDontRecord
                                    timeout:10
                                      error:&error];
    int status = [reply paramDescriptorForKeyword:keyErrorNumber].int32Value;
    require(reply && !status,
            [NSString stringWithFormat:@"Keynote event failed (%d/%ld).", status, (long)error.code]);
    return [reply paramDescriptorForKeyword:keyDirectObject];
}
static AE *get(AE *obj) { return event('getd', obj, 0, nil); }
static int countDocs(void) {
    return event('cnte', [AE nullDescriptor], 'kocl', [AE descriptorWithTypeCode:'docu']).int32Value;
}
static BOOL correctFile(void) {
    return countDocs() == 1 && [get(prop(doc, 'file')).fileURLValue.URLByResolvingSymlinksInPath.path
                                   isEqual:staged.URLByResolvingSymlinksInPath.path];
}
static void start(void) {
    NSWorkspace *ws = NSWorkspace.sharedWorkspace;
    NSArray *before = [NSRunningApplication runningApplicationsWithBundleIdentifier:bundle];
    NSURL *url = [ws URLForApplicationWithBundleIdentifier:bundle];
    require([url.path isEqual:@"/Applications/Keynote Creator Studio.app"] ||
                [url.path isEqual:@"/Applications/Keynote.app"],
            @"Install Keynote in Applications.");
    NSWorkspaceOpenConfiguration *options = [NSWorkspaceOpenConfiguration configuration];
    // Request a new process before giving it any document mutations.
    options.activates = NO;
    options.hides = YES;
    options.addsToRecentItems = NO;
    options.createsNewApplicationInstance = YES;
    options.allowsRunningApplicationSubstitution = NO;
    options.promptsUserIfNeeded = NO;
    options.arguments = @[
        @"-ApplePersistenceIgnoreState", @"YES", @"-NSQuitAlwaysKeepsWindows", @"NO",
        @"-NSShowAppCentricOpenPanelInsteadOfUntitledFile", @"NO"
    ];
    __block BOOL finished = NO;
    [ws openURLs:@[ staged ]
        withApplicationAtURL:url
               configuration:options
           completionHandler:^(NSRunningApplication *a, NSError *e) {
               instance = e ? nil : a;
               finished = YES;
           }];
    for (int i = 0; i < 200 && !finished; i++)
        pump(.05);
    require(instance && [instance.bundleIdentifier isEqual:bundle] && ![before containsObject:instance],
            @"A separate Keynote process is required.");
    for (NSRunningApplication *a in before)
        require(a.processIdentifier != instance.processIdentifier, @"Refusing a pre-existing process.");
    owned = YES;
    for (int i = 0; i < 180; i++) {
        require(!instance.active && !activated && !instance.terminated, @"Private instance unavailable.");
        if (!instance.hidden)
            [instance hide];
        pump(.06);
        if (instance.finishedLaunching && instance.hidden)
            break;
    }
    guard();
    doc = spec('docu', nil, 'indx', number(1));
    for (int i = 0; i < 80 && !countDocs(); i++)
        pump(.08);
    require(correctFile(), @"Expected exactly one temporary presentation.");
    app = [SBApplication applicationWithProcessIdentifier:instance.processIdentifier];
    require(app && app.running, @"Cannot address isolated Keynote.");
    app.sendMode = kAEWaitReply | kAENeverInteract | kAEDontRecord;
    app.timeout = 300;
}
static void stop(void) {
    if (!owned || instance.terminated || instance.active)
        return;
    pump(.08);
    if (instance.hidden && doc && correctFile())
        event('clos', doc, 'savo', [AE descriptorWithEnumCode:'no  ']);
    if (!instance.terminated && instance.hidden && countDocs() == 0)
        [instance terminate];
    for (int i = 0; i < 100 && !instance.terminated; i++)
        pump(.05);
}
static void setChecked(SBObject *obj, NSString *key, id value) {
    guard();
    [obj setValue:value forKey:key];
    require(!app.lastError, [NSString stringWithFormat:@"Keynote rejected %@.", key]);
}
static NSColor *color(NSString *hex) {
    unsigned rgb = 0;
    require(hex.length == 7 && [[NSScanner scannerWithString:[hex substringFromIndex:1]] scanHexInt:&rgb],
            @"Bad RGB color");
    return [NSColor colorWithSRGBRed:(rgb >> 16) / 255.0
                               green:(rgb >> 8 & 255) / 255.0
                                blue:(rgb & 255) / 255.0
                               alpha:1];
}
static void style(SBObject *table, NSDictionary *op) {
    SBObject *range = [[table elementArrayWithCode:'NmCR'] objectWithName:op[@"range"]];
    NSDictionary *keys = @{
        @"fill" : @"backgroundColor",
        @"text_color" : @"textColor",
        @"font_name" : @"fontName",
        @"font_size" : @"fontSize",
        @"alignment" : @"alignment",
        @"vertical_alignment" : @"verticalAlignment",
        @"wrap" : @"textWrap"
    };
    NSDictionary *alignment = @{
        @"left" : @((unsigned)'alft'),
        @"center" : @((unsigned)'actr'),
        @"right" : @((unsigned)'arit'),
        @"justify" : @((unsigned)'ajst'),
        @"top" : @((unsigned)'avtp'),
        @"bottom" : @((unsigned)'avbt')
    };
    for (NSString *k in keys) {
        id value = op[k];
        if (!value)
            continue;
        BOOL rgb = [k isEqual:@"fill"] || [k isEqual:@"text_color"];
        if (rgb)
            value = color(value);
        if ([k hasSuffix:@"alignment"])
            value = alignment[value];
        setChecked(range, keys[k], value);
        id actual = [range valueForKey:keys[k]];
        if (rgb) {
            NSColor *a = [actual colorUsingColorSpace:[NSColorSpace genericRGBColorSpace]];
            NSColor *b = value;
            require(a && fabs(a.redComponent - b.redComponent) < .005 &&
                        fabs(a.greenComponent - b.greenComponent) < .005 &&
                        fabs(a.blueComponent - b.blueComponent) < .005,
                    @"Keynote did not apply the requested color.");
        } else {
            require([actual isEqual:value],
                    [NSString stringWithFormat:@"Style readback failed for %@.", k]);
        }
    }
}
static NSString *address(int row, int col) {
    NSMutableString *s = [NSMutableString string];
    while (col) {
        col--;
        [s insertString:[NSString stringWithFormat:@"%c", 'A' + col % 26] atIndex:0];
        col /= 26;
    }
    return [s stringByAppendingFormat:@"%d", row];
}
static void cell(SBObject *t, int row, int col, id value) {
    if (value == NSNull.null)
        return;
    SBObject *c = [[t elementArrayWithCode:'NmCl'] objectWithName:address(row, col)];
    // ScriptingBridge sends JSON Booleans as numbers. Keynote parses these
    // literals into native Boolean cells. Archive readback checks the type.
    if (CFGetTypeID((__bridge CFTypeRef)value) == CFBooleanGetTypeID())
        value = [value boolValue] ? @"TRUE" : @"FALSE";
    setChecked(c, @"value", value);
}
static void duplicate(int page, int destination, int total) {
    AE *src = spec('KnSd', doc, 'indx', number(page));
    AE *ref = spec('KnSd', doc, 'indx', number(MIN(destination, total)));
    AE *loc = [AE recordDescriptor];
    [loc setDescriptor:ref forKeyword:'kobj'];
    [loc setDescriptor:[AE descriptorWithEnumCode:destination > total ? 'afte' : 'befo'] forKeyword:'kpos'];
    event('clon', src, 'insh', [loc coerceToDescriptorType:'insl']);
}
static AE *tableSpec(NSDictionary *op) {
    AE *slide = spec('KnSd', doc, 'indx', number([op[@"page"] intValue]));
    return spec('NmTb', slide, 'name', [AE descriptorWithString:op[@"name"]]);
}
static AE *cellSpec(NSDictionary *op) {
    NSString *key = address([op[@"row"] intValue], [op[@"column"] intValue]);
    return spec('NmCl', tableSpec(op), 'name', [AE descriptorWithString:key]);
}
static NSString *normalized(NSString *source) {
    NSString *s = [source.uppercaseString stringByReplacingOccurrencesOfString:@" " withString:@""];
    s = [s stringByReplacingOccurrencesOfString:@"×" withString:@"*"];
    s = [s stringByReplacingOccurrencesOfString:@"÷" withString:@"/"];
    return [s stringByReplacingOccurrencesOfString:@"−" withString:@"-"];
}
static void setFormula(SBObject *table, NSDictionary *op) {
    AE *target = cellSpec(op);
    AE *before = get(prop(target, 'NMCf'));
    id expected = op[@"expected_formula"];
    if (expected == NSNull.null)
        require(before.typeCodeValue == 'msng' && get(prop(target, 'NMCv')).typeCodeValue == 'msng',
                @"Expected an empty cell.");
    else
        require([before.stringValue isEqual:expected],
                @"Formula changed. Inspect the native source again.");
    id source = op[@"formula"];
    BOOL clear = source == NSNull.null;
    cell(table, [op[@"row"] intValue], [op[@"column"] intValue], clear ? @"" : source);
    AE *after = get(prop(target, 'NMCf'));
    if (clear)
        require(after.typeCodeValue == 'msng' && get(prop(target, 'NMCv')).typeCodeValue == 'msng',
                @"Keynote did not clear the cell.");
    else
        require([normalized(after.stringValue) isEqual:normalized(source)],
                @"Keynote did not accept the requested formula.");
}
static void readFormulas(NSArray *queries) {
    NSMutableArray *results = [NSMutableArray array];
    for (NSDictionary *query in queries) {
        guard();
        require(correctFile(), @"Staging document changed.");
        AE *source = get(prop(cellSpec(query), 'NMCf'));
        require([source.stringValue hasPrefix:@"="], @"Missing formula source.");
        [results addObject:source.stringValue];
    }
    NSData *data = [NSJSONSerialization dataWithJSONObject:results options:0 error:nil];
    require(data != nil, @"Formula readback failed.");
    [NSFileHandle.fileHandleWithStandardOutput writeData:data];
}
static void changeMerge(NSDictionary *op, NSString *region, BOOL merge) {
    guard();
    AE *range = spec('NmCR', tableSpec(op), 'name', [AE descriptorWithString:region]);
    event(merge ? 'MRGE' : 'SpUm', range, 0, nil);
}
static NSArray *sources(NSArray *queries, NSString *position) {
    NSMutableArray *out = [NSMutableArray array];
    for (NSDictionary *pair in queries) {
        guard();
        AE *target = spec('NmCl', tableSpec(pair), 'name', [AE descriptorWithString:pair[position]]);
        NSString *text = get(prop(target, 'NMCf')).stringValue;
        require([text hasPrefix:@"="], @"Keynote lost a formula during resize.");
        [out addObject:text];
    }
    return out;
}
static void perform(NSDictionary *job) {
    NSMutableArray *audit = [NSMutableArray array];
    SBObject *document = [app elementArrayWithCode:'docu'][0];
    SBElementArray *slides = [document elementArrayWithCode:'KnSd'];
    require(slides.count == [job[@"count"] unsignedIntegerValue], @"Slide count mismatch.");
    if (job[@"queries"]) {
        readFormulas(job[@"queries"]);
        return;
    }
    int selected = [job[@"selected"] intValue];
    if (!selected)
        selected = get(prop(get(prop(doc, 'crsl')), 'KSdN')).int32Value;
    for (NSDictionary *op in job[@"steps"]) {
        guard();
        require(correctFile(), @"Staging document changed.");
        NSString *action = op[@"op"];
        int p = [op[@"page"] intValue];
        int total = (int)slides.count;
        require(p >= 1 && p <= total, @"Unknown slide.");
        if ([action isEqual:@"duplicate_slide"]) {
            int dest = [op[@"position"] intValue];
            duplicate(p, dest, total);
            if (dest <= selected)
                selected++;
            require((int)slides.count == total + 1, @"Slide copy failed.");
            continue;
        }
        if ([action isEqual:@"delete_slide"]) {
            event('delo', spec('KnSd', doc, 'indx', number(p)), 0, nil);
            if (p < selected || selected == total)
                selected--;
            require((int)slides.count == total - 1, @"Slide deletion failed.");
            continue;
        }
        SBElementArray *tables = [slides[p - 1] elementArrayWithCode:'NmTb'];
        SBObject *t = nil;
        if ([action isEqual:@"add_table"]) {
            NSUInteger old = tables.count;
            SBObject *newTable = [[[app classForScriptingClass:@"table"] alloc]
                initWithProperties:@{@"rowCount" : op[@"rows"], @"columnCount" : op[@"columns"]}];
            [tables addObject:newTable];
            require(tables.count == old + 1, @"Table creation failed.");
            t = newTable;
            setChecked(t, @"name", op[@"name"]);
            t = [tables objectWithName:op[@"name"]];
            setChecked(t, @"headerRowCount", op[@"header_rows"]);
            setChecked(t, @"headerColumnCount", op[@"header_columns"]);
            int i = 0;
            for (NSArray *line in op[@"values"]) {
                i++;
                int j = 0;
                for (id value in line)
                    cell(t, i, ++j, value);
            }
            for (SBObject *col in [t elementArrayWithCode:'NMCo'])
                setChecked(col, @"width", op[@"column_width"]);
            for (SBObject *row in [t elementArrayWithCode:'NMRw'])
                setChecked(row, @"height", op[@"row_height"]);
            setChecked(
                t, @"position",
                [NSValue valueWithPoint:NSMakePoint([op[@"x"] doubleValue], [op[@"y"] doubleValue])]);
        } else {
            t = [tables objectWithName:op[@"name"]];
            require(t && [[t valueForKey:@"name"] isEqual:op[@"name"]], @"Unknown table.");
            if ([action isEqual:@"merge_cells"] || [action isEqual:@"unmerge_cells"]) {
                AE *table = tableSpec(op);
                for (NSString *key in op[@"check_empty"]) {
                    guard();
                    AE *target = spec('NmCl', table, 'name', [AE descriptorWithString:key]);
                    require(get(prop(target, 'NMCv')).typeCodeValue == 'msng' &&
                                get(prop(target, 'NMCf')).typeCodeValue == 'msng',
                            @"Merge would overwrite a cell.");
                }
                changeMerge(op, op[@"range"], [action isEqual:@"merge_cells"]);
            } else if ([action isEqual:@"set_table_formula"])
                setFormula(t, op);
            else if ([action isEqual:@"style_table"])
                style(t, op);
            else if ([action isEqual:@"set_table_cells"]) {
                AE *table = tableSpec(op);
                for (NSDictionary *entry in op[@"cells"]) {
                    int row = [entry[@"row"] intValue], col = [entry[@"column"] intValue];
                    AE *target = spec('NmCl', table, 'name', [AE descriptorWithString:address(row, col)]);
                    require(get(prop(target, 'NMCf')).typeCodeValue == 'msng',
                            @"Formula cell is protected.");
                    if (entry[@"expected"] == NSNull.null)
                        require(get(prop(target, 'NMCv')).typeCodeValue == 'msng',
                                @"Expected an empty cell.");
                    cell(t, row, col, entry[@"value"]);
                }
            } else {
                NSArray *before = sources(op[@"references"], @"from");
                for (NSString *region in op[@"split_ranges"])
                    changeMerge(op, region, NO);
                BOOL rows = [action hasSuffix:@"_rows"];
                SBElementArray *axis = [t elementArrayWithCode:rows ? 'NMRw' : 'NMCo'];
                int index = [op[@"index"] intValue] - 1;
                for (int j = 0; j < [op[@"count"] intValue]; j++) {
                    guard();
                    if ([action hasPrefix:@"insert_"]) {
                        NSString *kind = rows ? @"row" : @"column";
                        SBObject *item = [[[app classForScriptingClass:kind] alloc] initWithProperties:@{}];
                        if (index + j == (int)axis.count)
                            [axis addObject:item];
                        else
                            [axis insertObject:item atIndex:index + j];
                    } else if ([action hasPrefix:@"delete_"])
                        [axis removeObjectAtIndex:index];
                    else
                        require(NO, @"Unsupported operation.");
                }
                require(axis.count == [op[@"sizes"] count], @"Table axis count mismatch.");
                for (NSUInteger k = 0; k < axis.count; k++)
                    setChecked(axis[k], rows ? @"height" : @"width", op[@"sizes"][k]);
                for (NSString *region in op[@"restore_ranges"])
                    changeMerge(op, region, YES);
                NSArray *after = sources(op[@"references"], @"to");
                for (NSUInteger k = 0; k < before.count; k++) {
                    [audit addObject:before[k]];
                    [audit addObject:after[k]];
                }
            }
        }
        require([[t valueForKey:@"rowCount"] isEqual:op[@"rows"]] &&
                    [[t valueForKey:@"columnCount"] isEqual:op[@"columns"]],
                @"Table dimensions changed unexpectedly.");
    }
    guard();
    // Keep the saved selection on the original slide, even if its index moved.
    if (get(prop(get(prop(doc, 'crsl')), 'KSdN')).int32Value != selected)
        event('setd', prop(doc, 'crsl'), 'data', spec('KnSd', doc, 'indx', number(selected)));
    require(correctFile(), @"Staged file changed.");
    event('save', doc, 0, nil);
    guard();
    require(!get(prop(doc, 'imod')).booleanValue && correctFile(), @"Staging save incomplete.");
    if (audit.count) {
        NSData *data = [NSJSONSerialization dataWithJSONObject:audit options:0 error:nil];
        require(data != nil, @"Reference readback failed.");
        [NSFileHandle.fileHandleWithStandardOutput writeData:data];
    }
}
int main(void) {
    @autoreleasepool {
        staged = [NSURL fileURLWithPath:[NSFileManager.defaultManager.currentDirectoryPath
                                            stringByAppendingPathComponent:@"Stage.key"]];
        deadline = [NSDate dateWithTimeIntervalSinceNow:90];
        NSNotificationCenter *center = NSWorkspace.sharedWorkspace.notificationCenter;
        id observer = [center addObserverForName:NSWorkspaceDidActivateApplicationNotification
                                          object:nil
                                           queue:NSOperationQueue.mainQueue
                                      usingBlock:^(NSNotification *note) {
                                          NSRunningApplication *a =
                                              note.userInfo[NSWorkspaceApplicationKey];
                                          if ([a.bundleIdentifier isEqual:bundle])
                                              activated = YES;
                                      }];
        BOOL ok = NO;
        @try {
            NSData *data = [NSFileHandle.fileHandleWithStandardInput readDataToEndOfFile];
            NSDictionary *job = [NSJSONSerialization JSONObjectWithData:data options:0 error:nil];
            require([job isKindOfClass:NSDictionary.class], @"Expected a staging job.");
            start();
            perform(job);
            ok = YES;
        } @catch (NSException *e) {
            ok = NO;
        } @finally {
            @try {
                stop();
            } @catch (NSException *e) {
                ok = NO;
            }
            [center removeObserver:observer];
        }
        if (!ok || activated || !instance.terminated) {
            fprintf(stderr, "%s\n",
                    (failure ?: @"The hidden table worker did not finish safely.").UTF8String);
            return 1;
        }
        return 0;
    }
}
