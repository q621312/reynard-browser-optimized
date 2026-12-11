#import <AVFoundation/AVFoundation.h>
#import <Foundation/Foundation.h>
#import <objc/runtime.h>
#import <CoreFoundation/CoreFoundation.h>

typedef BOOL (*SetCategoryModeOptionsIMP)(id, SEL, AVAudioSessionCategory,
                                           AVAudioSessionMode,
                                           AVAudioSessionCategoryOptions,
                                           NSError **);
typedef BOOL (*SetCategoryOptionsIMP)(id, SEL, AVAudioSessionCategory,
                                       AVAudioSessionCategoryOptions,
                                       NSError **);
typedef BOOL (*SetCategoryErrorIMP)(id, SEL, AVAudioSessionCategory,
                                     NSError **);

static SetCategoryModeOptionsIMP gOriginalModeOptions = NULL;
static SetCategoryOptionsIMP gOriginalOptions = NULL;
static SetCategoryErrorIMP gOriginalSimple = NULL;
static BOOL gDidInstall = NO;

static BOOL BAMShouldMix(AVAudioSessionCategory category) {
    return [category isEqualToString:AVAudioSessionCategoryPlayback];
}

static BOOL BAMSetCategoryModeOptions(id self, SEL command,
                                      AVAudioSessionCategory category,
                                      AVAudioSessionMode mode,
                                      AVAudioSessionCategoryOptions options,
                                      NSError **error) {
    if (BAMShouldMix(category)) {
        options |= AVAudioSessionCategoryOptionMixWithOthers;
    }
    return gOriginalModeOptions(self, command, category, mode, options, error);
}

static BOOL BAMSetCategoryOptions(id self, SEL command,
                                  AVAudioSessionCategory category,
                                  AVAudioSessionCategoryOptions options,
                                  NSError **error) {
    if (BAMShouldMix(category)) {
        options |= AVAudioSessionCategoryOptionMixWithOthers;
    }
    return gOriginalOptions(self, command, category, options, error);
}

static BOOL BAMSetCategorySimple(id self, SEL command,
                                 AVAudioSessionCategory category,
                                 NSError **error) {
    BOOL result = gOriginalSimple(self, command, category, error);
    if (!result || !BAMShouldMix(category) || !gOriginalModeOptions) {
        return result;
    }

    // The legacy selector has no options parameter. Reapply the same category
    // and mode through the options-bearing API, preserving existing options.
    AVAudioSession *session = (AVAudioSession *)self;
    AVAudioSessionCategoryOptions options =
        session.categoryOptions | AVAudioSessionCategoryOptionMixWithOthers;
    NSError *mixError = nil;
    BOOL mixResult = gOriginalModeOptions(self,
        @selector(setCategory:mode:options:error:),
        category, session.mode, options, &mixError);
    if (!mixResult && mixError) {
        NSLog(@"[BackgroundAudioMix] Could not enable mixing: %@", mixError);
    }
    return mixResult;
}

static void BAMInstallHook(Class cls, SEL selector, IMP replacement, IMP *original) {
    Method method = class_getInstanceMethod(cls, selector);
    if (!method) return;
    *original = method_setImplementation(method, replacement);
}

__attribute__((constructor))
static void BAMInitialize(void) {
    @autoreleasepool {
        NSString *bundleID = (__bridge_transfer NSString *)
            CFBundleGetIdentifier(CFBundleGetMainBundle());
        if (![bundleID isEqualToString:@"com.r2"] || gDidInstall) return;

        Class cls = [AVAudioSession class];
        BAMInstallHook(cls,
            @selector(setCategory:mode:options:error:),
            (IMP)BAMSetCategoryModeOptions, (IMP *)&gOriginalModeOptions);
        BAMInstallHook(cls,
            @selector(setCategory:withOptions:error:),
            (IMP)BAMSetCategoryOptions, (IMP *)&gOriginalOptions);
        BAMInstallHook(cls,
            @selector(setCategory:error:),
            (IMP)BAMSetCategorySimple, (IMP *)&gOriginalSimple);

        gDidInstall = (gOriginalModeOptions != NULL ||
                       gOriginalOptions != NULL ||
                       gOriginalSimple != NULL);
        NSLog(@"[BackgroundAudioMix] %@ (category hooks: mode/options=%d, options=%d, simple=%d)",
              gDidInstall ? @"loaded" : @"no compatible AVAudioSession selectors",
              gOriginalModeOptions != NULL, gOriginalOptions != NULL,
              gOriginalSimple != NULL);
    }
}
