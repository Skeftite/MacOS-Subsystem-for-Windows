/* Clocks, calendar time and sleeping. */
#include "libsystem.h"

struct mac_tm {
    struct crt_tm c;       /* the nine fields both systems share */
    long long gmtoff;
    const char *zone;
};
struct mac_timespec { long long sec, nsec; };
struct mac_timeval { long long sec; int usec; };

/* Microseconds since 1970. */
static long long now_us(void)
{
    filetime t;
    GetSystemTimeAsFileTime(&t);
    long long v = (long long)(((uint64_t)t.high << 32) | t.low);
    return (v - 116444736000000000ll) / 10;
}

static MAC long long m_time(long long *out)
{
    long long t = now_us() / 1000000;
    if (out)
        *out = t;
    return t;
}

static MAC int m_gettimeofday(struct mac_timeval *tv, void *zone)
{
    (void)zone;
    long long us = now_us();
    if (tv) {
        tv->sec = us / 1000000;
        tv->usec = (int)(us % 1000000);
    }
    return 0;
}

static long long process_us(void)
{
    filetime created, exited, kernel, user;
    if (!GetProcessTimes(GetCurrentProcess(), &created, &exited, &kernel,
                         &user))
        return 0;
    return (long long)(((uint64_t)kernel.high << 32 | kernel.low) +
                       ((uint64_t)user.high << 32 | user.low)) / 10;
}

/* CLOCKS_PER_SEC is 1000000 on macOS. */
static MAC long long m_clock(void) { return process_us(); }

static MAC int m_clock_gettime(int id, struct mac_timespec *ts)
{
    long long us;
    if (id == 0) {                              /* REALTIME */
        us = now_us();
    } else if (id == 4 || id == 6 || id == 8) { /* MONOTONIC, UPTIME */
        int64_t count, rate;
        QueryPerformanceCounter(&count);
        QueryPerformanceFrequency(&rate);
        us = count / rate * 1000000 + count % rate * 1000000 / rate;
    } else if (id == 12) {                      /* PROCESS_CPUTIME */
        us = process_us();
    } else {
        mac_errno = 22;
        return -1;
    }
    ts->sec = us / 1000000;
    ts->nsec = us % 1000000 * 1000;
    return 0;
}

/* Round up: a sleep must never be shorter than asked. */
static void sleep_ms(unsigned long long ms)
{
    while (ms) {
        uint32_t part = ms > 1000000 ? 1000000 : (uint32_t)ms;
        Sleep(part);
        ms -= part;
    }
}

static MAC unsigned m_sleep(unsigned seconds)
{
    sleep_ms(seconds * 1000ull);
    return 0;
}

static MAC int m_usleep(unsigned us)
{
    sleep_ms((us + 999ull) / 1000);
    return 0;
}

static MAC int m_nanosleep(const struct mac_timespec *want,
                           struct mac_timespec *left)
{
    if (want->sec < 0 || want->nsec < 0 || want->nsec > 999999999) {
        mac_errno = 22;
        return -1;
    }
    sleep_ms(want->sec * 1000ull + (want->nsec + 999999) / 1000000);
    if (left)
        left->sec = left->nsec = 0;
    return 0;
}

static struct mac_tm *to_utc(const long long *t, struct mac_tm *out)
{
    struct crt_tm *c = _gmtime64(t);
    if (!c) {
        mac_errno = 84; /* EOVERFLOW */
        return 0;
    }
    out->c = *c;
    out->gmtoff = 0;
    out->zone = "UTC";
    return out;
}

static struct mac_tm *to_local(const long long *t, struct mac_tm *out)
{
    struct crt_tm *c = _localtime64(t);
    if (!c) {
        mac_errno = 84;
        return 0;
    }
    out->c = *c;
    struct crt_tm copy = out->c;
    out->gmtoff = _mkgmtime64(&copy) - *t;
    out->zone = "";        /* Windows has no short zone names */
    return out;
}

static struct mac_tm shared_tm;
static MAC struct mac_tm *m_gmtime(const long long *t)
{
    return to_utc(t, &shared_tm);
}
static MAC struct mac_tm *m_localtime(const long long *t)
{
    return to_local(t, &shared_tm);
}
static MAC struct mac_tm *m_gmtime_r(const long long *t, struct mac_tm *out)
{
    return to_utc(t, out);
}
static MAC struct mac_tm *m_localtime_r(const long long *t, struct mac_tm *out)
{
    return to_local(t, out);
}

static MAC long long m_mktime(struct mac_tm *tm)
{
    long long t = _mktime64(&tm->c);
    if (t != -1)
        to_local(&t, tm);
    return t;
}

static MAC double m_difftime(long long a, long long b)
{
    return (double)(a - b);
}

/* ---- strftime, in the "C" locale ------------------------------------- */

static const char *days[] = {"Sunday", "Monday", "Tuesday", "Wednesday",
                             "Thursday", "Friday", "Saturday"};
static const char *months[] = {
    "January", "February", "March", "April", "May", "June", "July",
    "August", "September", "October", "November", "December"};

struct text { char *buf; size_t cap, len; };

static void add(struct text *o, const char *s, size_t n)
{
    for (size_t i = 0; i < n && s[i]; i++, o->len++)
        if (o->len < o->cap)
            o->buf[o->len] = s[i];
}

static void number(struct text *o, const char *format, int value)
{
    char s[16];
    _snprintf(s, sizeof s - 1, format, value);
    s[sizeof s - 1] = 0;
    add(o, s, sizeof s);
}

static void expand(struct text *o, const char *f, const struct mac_tm *tm)
{
    const struct crt_tm *t = &tm->c;
    unsigned wday = (unsigned)t->wday % 7, mon = (unsigned)t->mon % 12;
    int year = t->year + 1900, hour12 = t->hour % 12 ? t->hour % 12 : 12;
    for (; *f; f++) {
        if (*f != '%' || !f[1]) {
            add(o, f, 1);
            continue;
        }
        switch (*++f) {
        case 'Y': number(o, "%d", year); break;
        case 'C': number(o, "%02d", year / 100); break;
        case 'y': number(o, "%02d", year % 100); break;
        case 'm': number(o, "%02d", t->mon + 1); break;
        case 'd': number(o, "%02d", t->mday); break;
        case 'e': number(o, "%2d", t->mday); break;
        case 'H': number(o, "%02d", t->hour); break;
        case 'I': number(o, "%02d", hour12); break;
        case 'M': number(o, "%02d", t->min); break;
        case 'S': number(o, "%02d", t->sec); break;
        case 'j': number(o, "%03d", t->yday + 1); break;
        case 'u': number(o, "%d", wday ? (int)wday : 7); break;
        case 'w': number(o, "%d", (int)wday); break;
        case 'p': add(o, t->hour < 12 ? "AM" : "PM", 2); break;
        case 'A': add(o, days[wday], 16); break;
        case 'a': add(o, days[wday], 3); break;
        case 'B': add(o, months[mon], 16); break;
        case 'b': case 'h': add(o, months[mon], 3); break;
        case 'F': expand(o, "%Y-%m-%d", tm); break;
        case 'T': case 'X': expand(o, "%H:%M:%S", tm); break;
        case 'R': expand(o, "%H:%M", tm); break;
        case 'D': case 'x': expand(o, "%m/%d/%y", tm); break;
        case 'c': expand(o, "%a %b %e %H:%M:%S %Y", tm); break;
        case 's': {
            struct crt_tm copy = *t;
            char s[24];
            _snprintf(s, sizeof s - 1, "%I64d",
                      _mkgmtime64(&copy) - tm->gmtoff);
            s[sizeof s - 1] = 0;
            add(o, s, sizeof s);
            break;
        }
        case 'z': {
            long long off = tm->gmtoff;
            add(o, off < 0 ? "-" : "+", 1);
            if (off < 0)
                off = -off;
            number(o, "%04d", (int)(off / 3600 * 100 + off / 60 % 60));
            break;
        }
        case 'Z': add(o, tm->zone ? tm->zone : "", 16); break;
        case 'n': add(o, "\n", 1); break;
        case 't': add(o, "\t", 1); break;
        default: add(o, f, 1); break;   /* including "%%" */
        }
    }
}

static MAC size_t m_strftime(char *buf, size_t size, const char *format,
                             const struct mac_tm *tm)
{
    struct text o = {buf, size ? size - 1 : 0, 0};
    expand(&o, format, tm);
    if (o.len >= size)
        return 0;
    buf[o.len] = 0;
    return o.len;
}

#define E(name) {"_" #name, (void *)m_##name}
const struct export time_exports[] = {
    E(time), E(gettimeofday), E(clock), E(clock_gettime), E(sleep),
    E(usleep), E(nanosleep), E(gmtime), E(localtime), E(gmtime_r),
    E(localtime_r), E(mktime), E(difftime), E(strftime),
    {0, 0},
};
