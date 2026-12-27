// Loaded by Wine's Mac driver in every Windows program that uses windows.
// wine.py compiles it into the engine; see patch_mac_app.
//
// 1. The Dock, the menu bar and Cmd+Tab show the program's name, not "wine".
// 2. Closing the last window quits the program. Some, such as Gemini, only hide
//    it and wait for a shortcut, which leaves an app with nothing to show.
#import <AppKit/AppKit.h>
#import <objc/runtime.h>
#include <crt_externs.h>
#include <libproc.h>
#include <signal.h>
#include <spawn.h>
#include <sys/sysctl.h>

// The Windows path of a program: its first argument that ends in .exe.
static NSString *programIn(NSArray<NSString *> *arguments) {
    for (NSString *argument in arguments) {
        if (![argument.lowercaseString hasSuffix:@".exe"]) continue;
        NSString *path = [argument stringByReplacingOccurrencesOfString:@"/" withString:@"\\"];
        // The first program keeps the Mac path it was started with.
        NSRange drive = [path rangeOfString:@"\\drive_c\\"];
        return drive.location == NSNotFound ? path
            : [@"C:\\" stringByAppendingString:[path substringFromIndex:NSMaxRange(drive)]];
    }
    return nil;
}

static NSString *program(void) {
    NSMutableArray *arguments = [NSMutableArray array];
    for (int i = 0; i < *_NSGetArgc(); i++) {
        const char *argument = (*_NSGetArgv())[i];   // Wine leaves some NULL
        NSString *text = argument ? [NSString stringWithUTF8String:argument] : nil;
        if (text) [arguments addObject:text];
    }
    return programIn(arguments);
}

static NSString *programName(void) {
    NSString *name = [program() componentsSeparatedByString:@"\\"].lastObject;
    if (name.length <= 4) return nil;
    name = [name substringToIndex:name.length - 4];
    if ([name isEqualToString:name.lowercaseString])  // notepad: Notepad
        name = [[name substringToIndex:1].uppercaseString
                stringByAppendingString:[name substringFromIndex:1]];
    return name;
}

// macOS has no public way to name a program that is not in an .app bundle.
// Chromium names its helper processes with these calls too.
static void setName(NSString *name) {
    CFBundleRef services = CFBundleGetBundleWithIdentifier(CFSTR("com.apple.LaunchServices"));
    if (!name || !services) return;
    CFTypeRef (*current)(void) = CFBundleGetFunctionPointerForName(
        services, CFSTR("_LSGetCurrentApplicationASN"));
    OSStatus (*set)(int, CFTypeRef, CFStringRef, CFTypeRef, CFDictionaryRef *) =
        CFBundleGetFunctionPointerForName(services, CFSTR("_LSSetApplicationInformationItem"));
    CFStringRef *key = CFBundleGetDataPointerForName(services, CFSTR("_kLSDisplayNameKey"));
    CFTypeRef app = current ? current() : NULL;
    if (app && set && key) set(-2 /* this session */, app, *key, (__bridge CFTypeRef)name, NULL);
}

static BOOL hasWindows(void) {
    if (NSApp.hidden) return YES;
    for (NSWindow *window in NSApp.windows)
        if ([window isKindOfClass:NSClassFromString(@"WineWindow")] &&
            (window.miniaturized || (window.visible && window.alphaValue > 0 &&
                                     window.frame.size.width > 1 && window.frame.size.height > 1)))
            return YES;
    return NO;
}

// The user asked to close a window. A program that asks a question first, or
// opens another window, still has one after this time.
static void closing(void) {
    static NSUInteger latest;
    NSUInteger this = ++latest;
    for (int i = 1; i <= 2; i++)
        dispatch_after(dispatch_time(DISPATCH_TIME_NOW, i * 1500 * NSEC_PER_MSEC),
                       dispatch_get_main_queue(), ^{
            if (this != latest) return;
            if (hasWindows()) latest++;
            else if (i == 2) [NSApp terminate:nil];
        });
}

// The arguments of a process of the same bottle (Windows C: drive).
static NSArray<NSString *> *argumentsOf(pid_t pid) {
    int name[] = {CTL_KERN, KERN_PROCARGS2, pid};
    size_t size = 0;
    if (sysctl(name, 3, NULL, &size, NULL, 0) || size <= sizeof(int)) return nil;
    NSMutableData *data = [NSMutableData dataWithLength:size];
    if (sysctl(name, 3, data.mutableBytes, &size, NULL, 0) || size <= sizeof(int)) return nil;
    int count = *(const int *)data.bytes;
    const char *p = (const char *)data.bytes + sizeof(int);
    const char *end = (const char *)data.bytes + size;
    NSString *bottle = [NSString stringWithFormat:@"WINEPREFIX=%s", getenv("WINEPREFIX") ?: ""];
    if (!memmem(p, end - p, bottle.UTF8String, strlen(bottle.UTF8String) + 1)) return nil;
    p += strnlen(p, end - p);  // the Mac program
    while (p < end && !*p) p++;
    NSMutableArray *arguments = [NSMutableArray array];
    for (; count > 0 && p < end; count--) {
        size_t length = strnlen(p, end - p);
        NSString *argument = [[NSString alloc] initWithBytes:p length:length
                                                    encoding:NSUTF8StringEncoding];
        if (argument) [arguments addObject:argument];
        p += length + 1;
    }
    return arguments;
}

// Helpers of an installed program, such as GeminiAppLauncher.exe, that run from
// its folder. Once this program has gone they have nothing left to do.
static void quitHelpers(void) {
    NSString *path = program().lowercaseString;
    NSRange slash = [path rangeOfString:@"\\" options:NSBackwardsSearch];
    if (!path || slash.location == NSNotFound ||
        !([path containsString:@"\\appdata\\"] || [path containsString:@"\\program files"]))
        return;
    NSString *folder = [path substringToIndex:slash.location + 1];
    char mine[PROC_PIDPATHINFO_MAXSIZE], other[PROC_PIDPATHINFO_MAXSIZE];
    if (proc_pidpath(getpid(), mine, sizeof mine) <= 0) return;
    pid_t pids[8192];
    int count = proc_listallpids(pids, sizeof pids);
    NSMutableArray *helpers = [NSMutableArray array];
    for (int i = 0; i < count; i++) {
        if (pids[i] == getpid() || proc_pidpath(pids[i], other, sizeof other) <= 0 ||
            strcmp(mine, other)) continue;
        if ([programIn(argumentsOf(pids[i])).lowercaseString hasPrefix:folder])
            [helpers addObject:@(pids[i]).stringValue];
    }
    if (!helpers.count) return;
    // Wait outside this process: the program may still refuse to quit.
    NSString *script = [NSString stringWithFormat:
        @"for i in $(seq 100); do kill -0 %d 2>/dev/null || { kill %@ 2>/dev/null; exit; }; "
        @"sleep 0.1; done", getpid(), [helpers componentsJoinedByString:@" "]];
    char *arguments[] = {"/bin/sh", "-c", (char *)script.UTF8String, NULL};
    char *environment[] = {"PATH=/usr/bin:/bin", NULL};
    posix_spawn(&(pid_t){0}, arguments[0], NULL, NULL, arguments, environment);
}

static void replace(NSString *class, SEL selector, id (^make)(IMP original)) {
    Method method = class_getInstanceMethod(NSClassFromString(class), selector);
    if (method)
        method_setImplementation(method, imp_implementationWithBlock(
            make(method_getImplementation(method))));
}

__attribute__((constructor)) static void start(void) {
    @autoreleasepool {
        NSString *controller = @"WineApplicationController";
        // Wine is about to show the program in the Dock.
        SEL show = @selector(transformProcessToForeground:);
        replace(controller, show, ^id(IMP original) {
            return ^(id self, BOOL activate) {
                if (NSApp.activationPolicy != NSApplicationActivationPolicyRegular) {
                    NSString *name = programName();
                    if (name)  // for "Hide" and "Quit" in the menu
                        [(NSMutableDictionary *)NSBundle.mainBundle.infoDictionary
                            setValue:name forKey:@"CFBundleName"];
                    setName(name);
                }
                ((void (*)(id, SEL, BOOL))original)(self, show, activate);
            };
        });
        SEL should = @selector(applicationShouldTerminate:);
        replace(controller, should, ^id(IMP original) {
            return ^NSApplicationTerminateReply(id self, id sender) {
                quitHelpers();
                return ((NSApplicationTerminateReply (*)(id, SEL, id))original)(self, should, sender);
            };
        });
        // The Mac close button.
        SEL close = @selector(windowShouldClose:);
        replace(@"WineWindow", close, ^id(IMP original) {
            return ^BOOL(id self, id sender) {
                closing();
                return ((BOOL (*)(id, SEL, id))original)(self, close, sender);
            };
        });
        // A close button that the program draws itself is in the top right corner.
        SEL handle = @selector(handleEvent:);
        replace(controller, handle, ^id(IMP original) {
            return ^BOOL(id self, NSEvent *event) {
                NSWindow *window = event.window;
                if (event.type == NSEventTypeLeftMouseUp && window.frame.size.width > 200) {
                    NSPoint p = event.locationInWindow;
                    CGFloat right = window.frame.size.width - p.x;
                    CGFloat top = window.frame.size.height - p.y;
                    if (right >= 0 && right < 50 && top >= 0 && top < 50) closing();
                }
                return ((BOOL (*)(id, SEL, NSEvent *))original)(self, handle, event);
            };
        });
    }
}
