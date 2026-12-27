/* Added to Wine's CreateProcessInternalW: start Electron apps with
 * --in-process-gpu.
 *
 * Chromium draws its windows from a separate GPU process. On a Mac, Wine can
 * only show what a window's own process draws, so those windows stay blank.
 *
 * On ARM64 it also adds --no-sandbox. Chromium's sandbox rewrites the system
 * calls in ntdll, whose ARM64 code in Wine is not what it expects, so none of
 * the app's other processes would start.
 *
 * An app counts as Electron if chrome_100_percent.pak is next to it. Helper
 * processes (--type=...) and Electron running as plain Node are left alone.
 *
 * build.py turns this into KERNELBASE_PATCHES in mswlib/wine.py.
 */
typedef unsigned short W;
typedef unsigned int D;
typedef __SIZE_TYPE__ S;

#define GPU 17
#ifdef __aarch64__
#undef GPU
#define GPU 30
#define PEB "ldr %0, [x18, #0x60]"
enum { HEAP = 0x30, PARAMS = 0x20, ENVIRONMENT = 0x80 };
#elif defined(__x86_64__)
#define PEB "movq %%gs:0x60, %0"
enum { HEAP = 0x30, PARAMS = 0x20, ENVIRONMENT = 0x80 };
#else
#define PEB "movl %%fs:0x30, %0"
enum { HEAP = 0x18, PARAMS = 0x10, ENVIRONMENT = 0x48 };
#endif

typedef D (__stdcall *attributes_t)(const W *);
typedef void *(__stdcall *alloc_t)(void *, D, S);
typedef int (__stdcall *free_t)(void *, D, void *);

/* build.py puts these strings after the code, without terminators. */
struct strings
{
    char pak[22];      /* chrome_100_percent.pak */
    char type[7];      /* --type= */
    char gpu[GPU];     /*  --in-process-gpu, and on ARM64 --no-sandbox */
    char end[4];       /*  --  */
    char node[21];     /* ELECTRON_RUN_AS_NODE= */
};

static inline __attribute__((always_inline))
int starts( const W *s, const char *with, int len )
{
    for (int i = 0; i < len; i++) if (s[i] != with[i]) return 0;
    return 1;
}

/* Returns the command line to use. "original" is the caller's own; any other
 * one was allocated by Wine, which also frees the one returned. */
W *fix( const W *app, W *cmd, W *original, attributes_t attributes,
        alloc_t *alloc, free_t *release, const W *env, D flags,
        const struct strings *str )
{
    volatile W buffer[420];
    W *path = (W *)buffer, *new;
    int i, len, slash = -1, at = -1;
    const char *peb;
    void *heap;

    __asm__( PEB : "=r" (peb) );
    heap = *(void **)(peb + HEAP);

    for (i = 0; app[i]; i++)
    {
        if (i >= 380) return cmd;
        path[i] = app[i];
        if (app[i] == '\\' || app[i] == '/') slash = i;
    }
    if (slash < 0) return cmd;
    for (i = 0; i < 22; i++) path[slash + 1 + i] = str->pak[i];
    path[slash + 23] = 0;
    if (attributes( path ) == ~0u) return cmd;

    for (len = 0; cmd[len]; len++)
    {
        if (starts( cmd + len, str->type, 7 )) return cmd;
        if (starts( cmd + len, str->gpu, 17 )) return cmd;
        if (at < 0 && starts( cmd + len, str->end, 4 )) at = len;
    }
    if (at < 0) at = len;

    if (!env) env = *(const W **)(*(const char **)(peb + PARAMS) + ENVIRONMENT);
    else if (!(flags & 0x400)) env = 0;     /* CREATE_UNICODE_ENVIRONMENT */
    while (env && *env)
    {
        if (starts( env, str->node, 21 )) return cmd;
        while (*env) env++;
        env++;
    }

    if (!(new = (*alloc)( heap, 0, (len + GPU + 1) * sizeof(W) ))) return cmd;
    for (i = 0; i < at; i++) new[i] = cmd[i];
    for (i = 0; i < GPU; i++) new[at + i] = str->gpu[i];
    for (i = at; i <= len; i++) new[i + GPU] = cmd[i];
    if (cmd != original) (*release)( heap, 0, cmd );
    return new;
}
