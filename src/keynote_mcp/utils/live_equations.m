// Ordinary file coordination lets Keynote reacquire the contents of its document.
// NSFileCoordinatorWritingForReplacing can cause the presenter to close it.
#import <Foundation/Foundation.h>
#import <CommonCrypto/CommonDigest.h>
#import <sys/stat.h>

static NSString *digest(NSURL *file) {
    NSInputStream *input = [NSInputStream inputStreamWithURL:file];
    if (!input) return nil;
    [input open];
    CC_SHA256_CTX ctx;
    CC_SHA256_Init(&ctx);
    unsigned char buf[65536], sha[CC_SHA256_DIGEST_LENGTH];
    NSInteger n;
    while ((n = [input read:buf maxLength:sizeof(buf)]) > 0)
        CC_SHA256_Update(&ctx, buf, (CC_LONG)n);
    [input close];
    if (n < 0) return nil;
    CC_SHA256_Final(sha, &ctx);
    NSMutableString *hex = [NSMutableString string];
    for (NSUInteger i=0; i<sizeof(sha); i++) [hex appendFormat:@"%02x",sha[i]];
    return hex;
}

int main(int argc, char **argv) {
    @autoreleasepool {
        if (argc != 5) return 1;
        NSURL *original = [NSURL fileURLWithPath:@(argv[1])];
        NSURL *staged = [NSURL fileURLWithPath:@(argv[2])];
        NSString *expected = @(argv[3]), *updated = @(argv[4]);
        NSFileCoordinator *coordinator = [[NSFileCoordinator alloc] initWithFilePresenter:nil];
        NSError *error = nil;
        __block int status = 2;
        [coordinator coordinateWritingItemAtURL:original options:0 error:&error
            byAccessor:^(NSURL *target) {
                struct stat info;
                if (![target.path isEqual:original.path] ||
                    lstat(target.fileSystemRepresentation, &info) != 0 ||
                    !S_ISREG(info.st_mode) || info.st_nlink != 1 ||
                    ![digest(staged) isEqual:updated] ||
                    ![digest(target) isEqual:expected]) {
                    status = 3;
                    return;
                }
                NSError *failure = nil;
                BOOL ok = [NSFileManager.defaultManager replaceItemAtURL:target
                    withItemAtURL:staged backupItemName:nil options:0
                    resultingItemURL:nil error:&failure];
                status = ok && [digest(target) isEqual:updated] ? 0 : 4;
            }];
        return error ? 2 : status;
    }
}
