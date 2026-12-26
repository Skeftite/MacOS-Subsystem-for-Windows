/* Stand-ins for the parts of macOS's libSystem that programs import. */
#include "win.h"
#include "libsystem.h"

/* ---- printf ---------------------------------------------------------- */

struct args {
    uint64_t gp[6];
    uint64_t fp[8];
    const uint64_t *stack;
    int gpi, fpi;
};

/* thunks.s fills gp, fp and stack; the counters live in our copy. */
struct saved { uint64_t gp[6], fp[8]; const uint64_t *stack; };

static uint64_t next_int(struct args *a)
{
    return a->gpi < 6 ? a->gp[a->gpi++] : *a->stack++;
}

static double next_double(struct args *a)
{
    union { uint64_t u; double d; } v;
    v.u = a->fpi < 8 ? a->fp[a->fpi++] : *a->stack++;
    return v.d;
}

struct out { char *buf; size_t cap, len; FILE *file; };

static void emit(struct out *o, const char *s, size_t n)
{
    if (o->file)
        fwrite(s, 1, n, o->file);
    else if (o->len < o->cap) {
        size_t room = o->cap - o->len;
        memcpy(o->buf + o->len, s, n < room ? n : room);
    }
    o->len += n;
}

static void pad(struct out *o, int n)
{
    while (n-- > 0)
        emit(o, " ", 1);
}

/* Read the arguments the Mac way and let msvcrt format one value at a time.
   Note that "long" is 64 bits on macOS and 32 on Windows. */
static int format(struct out *o, const char *f, struct args *a)
{
    while (*f) {
        const char *start = f;
        while (*f && *f != '%')
            f++;
        emit(o, start, (size_t)(f - start));
        if (!*f)
            break;
        f++;

        char flags[8];
        int nflags = 0, width = 0, precision = -1, left = 0, wide = 0, half = 0;
        while (*f && strchr("-+ #0", *f)) {
            if (*f == '-')
                left = 1;
            else if (nflags < 6)
                flags[nflags++] = *f;
            f++;
        }
        if (*f == '*') {
            width = (int)next_int(a);
            if (width < 0) { left = 1; width = -width; }
            f++;
        } else
            while (*f >= '0' && *f <= '9')
                width = width * 10 + (*f++ - '0');
        if (*f == '.') {
            f++;
            precision = 0;
            if (*f == '*') { precision = (int)next_int(a); f++; }
            else
                while (*f >= '0' && *f <= '9')
                    precision = precision * 10 + (*f++ - '0');
        }
        while (*f && strchr("hlzjtq", *f)) {
            if (*f == 'h') half++;
            else wide = 1;
            f++;
        }

        char conv = *f ? *f++ : 0;
        if (conv == '%') { emit(o, "%", 1); continue; }
        if (conv == 'c') {
            char c = (char)next_int(a);
            if (!left) pad(o, width - 1);
            emit(o, &c, 1);
            if (left) pad(o, width - 1);
            continue;
        }
        if (conv == 's') {
            const char *s = (const char *)next_int(a);
            if (!s) s = "(null)";
            size_t n = 0;
            while ((precision < 0 || n < (size_t)precision) && s[n])
                n++;
            if (!left) pad(o, width - (int)n);
            emit(o, s, n);
            if (left) pad(o, width - (int)n);
            continue;
        }

        char spec[32], value[512];
        int i = 0;
        if (width > 400) width = 400;
        if (precision > 100) precision = 100;
        spec[i++] = '%';
        if (left) spec[i++] = '-';
        memcpy(spec + i, flags, (size_t)nflags);
        i += nflags;
        spec[i++] = '*';
        if (precision >= 0) { spec[i++] = '.'; spec[i++] = '*'; }

        int n = -1;
        if (conv && strchr("diouxXp", conv)) {
            uint64_t v = next_int(a);
            if (conv == 'p') {
                n = _snprintf(value, sizeof value, "0x%I64x", v);
            } else {
                int is_signed = conv == 'd' || conv == 'i';
                if (!wide && half == 1)
                    v = is_signed ? (uint64_t)(int64_t)(short)v
                                  : (uint64_t)(unsigned short)v;
                else if (!wide && half >= 2)
                    v = is_signed ? (uint64_t)(int64_t)(signed char)v
                                  : (uint64_t)(unsigned char)v;
                else if (!wide)
                    v = is_signed ? (uint64_t)(int64_t)(int)v
                                  : (uint64_t)(uint32_t)v;
                spec[i++] = 'I'; spec[i++] = '6'; spec[i++] = '4';
                spec[i++] = conv; spec[i] = 0;
                n = precision >= 0
                    ? _snprintf(value, sizeof value, spec, width, precision, v)
                    : _snprintf(value, sizeof value, spec, width, v);
            }
        } else if (conv && strchr("fFeEgG", conv)) {
            double d = next_double(a);
            spec[i++] = conv == 'F' ? 'f' : conv;
            spec[i] = 0;
            n = precision >= 0
                ? _snprintf(value, sizeof value, spec, width, precision, d)
                : _snprintf(value, sizeof value, spec, width, d);
        } else {
            fprintf(__iob_func() ? (FILE *)((char *)__iob_func() + 96) : 0,
                    "msw: unsupported printf conversion %%%c\n", conv);
            exit(126);
        }
        if (n < 0 || n > (int)sizeof value)
            n = sizeof value;
        emit(o, value, (size_t)n);
    }
    return (int)o->len;
}

static int to_file(FILE *file, const char *f, const struct saved *s, int used)
{
    struct args a;
    memcpy(&a, s, sizeof *s);
    a.gpi = used;
    a.fpi = 0;
    struct out o = {0, 0, 0, file};
    return format(&o, f, &a);
}

static int to_string(char *buf, size_t size, const char *f,
                     const struct saved *s, int used)
{
    struct args a;
    memcpy(&a, s, sizeof *s);
    a.gpi = used;
    a.fpi = 0;
    struct out o = {buf, size ? size - 1 : 0, 0, 0};
    int n = format(&o, f, &a);
    if (size)
        buf[o.len < size ? o.len : size - 1] = 0;
    return n;
}

static FILE *std_stream(int i)
{
    return (FILE *)((char *)__iob_func() + 48 * i);
}

MAC int impl_printf(struct saved *s)
{
    return to_file(std_stream(1), (const char *)s->gp[0], s, 1);
}

MAC int impl_fprintf(struct saved *s)
{
    return to_file((FILE *)s->gp[0], (const char *)s->gp[1], s, 2);
}

MAC int impl_sprintf(struct saved *s)
{
    return to_string((char *)s->gp[0], (size_t)-1 >> 1,
                     (const char *)s->gp[1], s, 2);
}

MAC int impl_snprintf(struct saved *s)
{
    return to_string((char *)s->gp[0], s->gp[1], (const char *)s->gp[2], s, 3);
}

/* __sprintf_chk(buf, flag, object_size, format, ...) */
MAC int impl_sprintf_chk(struct saved *s)
{
    int n = to_string((char *)s->gp[0], s->gp[2], (const char *)s->gp[3], s, 4);
    if ((size_t)n >= s->gp[2])
        abort();
    return n;
}

/* __snprintf_chk(buf, size, flag, object_size, format, ...) */
MAC int impl_snprintf_chk(struct saved *s)
{
    if (s->gp[1] > s->gp[3])
        abort();
    return to_string((char *)s->gp[0], s->gp[1], (const char *)s->gp[4], s, 5);
}

void thunk_printf(void), thunk_fprintf(void), thunk_sprintf(void),
     thunk_snprintf(void), thunk_sprintf_chk(void), thunk_snprintf_chk(void),
     thunk_chkstk(void);

/* ---- everything else ------------------------------------------------- */

#define WRAP(ret, name, params, call) \
    static MAC ret m_##name params { return call; }
#define WRAPV(name, params, call) \
    static MAC void m_##name params { call; }

WRAPV(exit, (int c), exit(c))
WRAPV(_exit, (int c), (fflush(0), _exit(c)))
WRAPV(abort, (void), abort())
/* The Mac program's own UTF-8 environment, not msvcrt's. */
char **mac_environment;

static MAC char *m_getenv(const char *name)
{
    size_t n = strlen(name);
    for (char **e = mac_environment; e && *e; e++)
        if (!strncmp(*e, name, n) && (*e)[n] == '=')
            return *e + n + 1;
    return 0;
}
WRAP(void *, malloc, (size_t n), malloc(n))
WRAP(void *, calloc, (size_t n, size_t s), calloc(n, s))
WRAP(void *, realloc, (void *p, size_t n), realloc(p, n))
WRAPV(free, (void *p), free(p))
WRAP(void *, memcpy, (void *d, const void *s, size_t n), memcpy(d, s, n))
WRAP(void *, memmove, (void *d, const void *s, size_t n), memmove(d, s, n))
WRAP(void *, memset, (void *d, int c, size_t n), memset(d, c, n))
WRAP(int, memcmp, (const void *a, const void *b, size_t n), memcmp(a, b, n))
WRAPV(bzero, (void *d, size_t n), memset(d, 0, n))
WRAP(size_t, strlen, (const char *s), strlen(s))
WRAP(int, strcmp, (const char *a, const char *b), strcmp(a, b))
WRAP(int, strncmp, (const char *a, const char *b, size_t n), strncmp(a, b, n))
WRAP(char *, strcpy, (char *d, const char *s), strcpy(d, s))
WRAP(char *, strncpy, (char *d, const char *s, size_t n), strncpy(d, s, n))
WRAP(char *, strcat, (char *d, const char *s), strcat(d, s))
WRAP(char *, strchr, (const char *s, int c), strchr(s, c))
WRAP(char *, strrchr, (const char *s, int c), strrchr(s, c))
WRAP(char *, strstr, (const char *s, const char *t), strstr(s, t))
WRAP(char *, strdup, (const char *s), _strdup(s))
WRAP(int, atoi, (const char *s), atoi(s))
WRAP(long long, atol, (const char *s), _strtoi64(s, 0, 10))
static MAC long long m_strtol(const char *s, char **e, int b)
{
    *_errno() = 0;
    long long v = _strtoi64(s, e, b);
    if (*_errno()) errno_from_crt();
    return v;
}
WRAP(unsigned long long, strtoul, (const char *s, char **e, int b),
     _strtoui64(s, e, b))
WRAP(double, strtod, (const char *s, char **e), strtod(s, e))
WRAP(double, atof, (const char *s), strtod(s, 0))
WRAP(int, toupper, (int c), toupper(c))
WRAP(int, tolower, (int c), tolower(c))
WRAP(int, fclose, (FILE *f), fclose(f))
WRAP(int, fflush, (FILE *f), fflush(f))
WRAP(size_t, fread, (void *p, size_t s, size_t n, FILE *f), fread(p, s, n, f))
WRAP(size_t, fwrite, (const void *p, size_t s, size_t n, FILE *f),
     fwrite(p, s, n, f))
WRAP(char *, fgets, (char *b, int n, FILE *f), fgets(b, n, f))
WRAP(int, fgetc, (FILE *f), fgetc(f))
WRAP(int, getchar, (void), fgetc(std_stream(0)))
WRAP(int, fputc, (int c, FILE *f), fputc(c, f))
WRAP(int, fputs, (const char *s, FILE *f), fputs(s, f))
WRAP(int, putchar, (int c), fputc(c, std_stream(1)))
WRAP(int, puts, (const char *s),
     (fputs(s, std_stream(1)), fputc('\n', std_stream(1))))

static MAC void *m_memcpy_chk(void *d, const void *s, size_t n, size_t cap)
{
    if (n > cap) abort();
    return memcpy(d, s, n);
}

static MAC char *m_strcpy_chk(char *d, const char *s, size_t cap)
{
    if (strlen(s) >= cap) abort();
    return strcpy(d, s);
}

/* qsort must call back into Mac code, so msvcrt's cannot be used. */
typedef MAC int (*compare_fn)(const void *, const void *);

static void sift(char *base, size_t root, size_t n, size_t size, compare_fn cmp)
{
    for (size_t child; (child = 2 * root + 1) < n; root = child) {
        if (child + 1 < n &&
            cmp(base + child * size, base + (child + 1) * size) < 0)
            child++;
        char *a = base + root * size, *b = base + child * size;
        if (cmp(a, b) >= 0)
            return;
        for (size_t i = 0; i < size; i++) {
            char t = a[i]; a[i] = b[i]; b[i] = t;
        }
    }
}

static MAC void m_qsort(char *base, size_t n, size_t size, compare_fn cmp)
{
    for (size_t i = n / 2; i-- > 0;)
        sift(base, i, n, size, cmp);
    for (size_t end = n; end > 1; end--) {
        for (size_t i = 0; i < size; i++) {
            char t = base[i];
            base[i] = base[(end - 1) * size + i];
            base[(end - 1) * size + i] = t;
        }
        sift(base, 0, end - 1, size, cmp);
    }
}

static MAC void m_stack_chk_fail(void)
{
    fputs("msw: stack smashing detected\n", std_stream(2));
    abort();
}

/* Variables that programs read directly. */
static FILE *mac_stdin, *mac_stdout, *mac_stderr;
static uint64_t stack_guard = 0x595e9fbd94fda700ull;

#define E(name) {"_" #name, (void *)m_##name}
static const struct { const char *name; void *address; } exports[] = {
    E(exit), E(_exit), E(abort), E(getenv), E(malloc), E(calloc), E(realloc),
    E(free), E(memcpy), E(memmove), E(memset), E(memcmp), E(bzero),
    E(strlen), E(strcmp), E(strncmp), E(strcpy), E(strncpy), E(strcat),
    E(strchr), E(strrchr), E(strstr), E(strdup), E(atoi), E(atol), E(atof),
    E(strtol), E(strtoul), E(strtod), E(toupper), E(tolower),
    E(fclose), E(fflush), E(fread), E(fwrite), E(fgets), E(fgetc),
    E(getchar), E(fputc), E(fputs), E(putchar), E(puts), E(qsort),
    {"____chkstk_darwin", (void *)thunk_chkstk},
    {"dyld_stub_binder", (void *)m_abort}, /* never called: bound early */
    {"___bzero", (void *)m_bzero},
    {"___memcpy_chk", (void *)m_memcpy_chk},
    {"___strcpy_chk", (void *)m_strcpy_chk},
    {"___stack_chk_fail", (void *)m_stack_chk_fail},
    {"___stack_chk_guard", &stack_guard},
    {"___stdinp", &mac_stdin},
    {"___stdoutp", &mac_stdout},
    {"___stderrp", &mac_stderr},
    {"_printf", (void *)thunk_printf},
    {"_fprintf", (void *)thunk_fprintf},
    {"_sprintf", (void *)thunk_sprintf},
    {"_snprintf", (void *)thunk_snprintf},
    {"___sprintf_chk", (void *)thunk_sprintf_chk},
    {"___snprintf_chk", (void *)thunk_snprintf_chk},
};

void libsystem_init(void)
{
    mac_stdin = std_stream(0);
    mac_stdout = std_stream(1);
    mac_stderr = std_stream(2);
    /* Mac programs expect bytes to pass through unchanged. */
    for (int fd = 0; fd < 3; fd++)
        _setmode(fd, 0x8000);
}

void *libsystem_lookup(const char *name)
{
    for (size_t i = 0; i < sizeof exports / sizeof exports[0]; i++)
        if (!strcmp(name, exports[i].name))
            return exports[i].address;
    const struct export *more[] = {file_exports, time_exports};
    for (size_t i = 0; i < sizeof more / sizeof more[0]; i++)
        for (const struct export *e = more[i]; e->name; e++)
            if (!strcmp(name, e->name))
                return e->address;
    return 0;
}

/* The linker wants this symbol whenever floating point is used. */
int _fltused = 1;
