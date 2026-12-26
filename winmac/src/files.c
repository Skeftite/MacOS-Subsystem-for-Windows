/* Files and directories. Paths arrive as UTF-8, as they do on macOS. */
#include "libsystem.h"

int mac_errno;

/* msvcrt numbers match macOS up to 34, apart from these. */
void errno_from_crt(void)
{
    int e = *_errno();
    mac_errno = e == 11 ? 35    /* EAGAIN */
              : e == 36 ? 11    /* EDEADLK */
              : e == 38 ? 63    /* ENAMETOOLONG */
              : e == 41 ? 66    /* ENOTEMPTY */
              : e == 42 ? 92    /* EILSEQ */
              : e;
}

void errno_from_windows(void)
{
    switch (GetLastError()) {
    case 2: case 3: case 123: mac_errno = 2; break;   /* ENOENT */
    case 5: case 32: mac_errno = 13; break;           /* EACCES */
    case 80: case 183: mac_errno = 17; break;         /* EEXIST */
    case 145: mac_errno = 66; break;                  /* ENOTEMPTY */
    case 267: mac_errno = 20; break;                  /* ENOTDIR */
    default: mac_errno = 5;                           /* EIO */
    }
}

static int crt(long long result)
{
    if (result < 0)
        errno_from_crt();
    return (int)result;
}

static int win(int ok)
{
    if (!ok)
        errno_from_windows();
    return ok ? 0 : -1;
}

#define PATH_CHARS 4096

static int widen(const char *path, wchar_t *out)
{
    if (MultiByteToWideChar(65001, 0, path, -1, out, PATH_CHARS))
        return 1;
    mac_errno = 63;
    return 0;
}

#define WIDE(name, path) \
    wchar_t name[PATH_CHARS]; \
    if (!widen(path, name))

FILE *open_utf8(const char *path, const char *mode)
{
    WIDE(w, path) return 0;
    /* Always binary: macOS has no text mode. */
    wchar_t m[4] = {(wchar_t)mode[0], 'b', 0, 0};
    if (strchr(mode, '+'))
        m[2] = '+';
    FILE *f = _wfopen(w, m);
    if (!f)
        errno_from_crt();
    return f;
}

static MAC FILE *m_fopen(const char *path, const char *mode)
{
    return open_utf8(path, mode);
}

static MAC int m_open(const char *path, int flags, int mode)
{
    WIDE(w, path) return -1;
    int f = (flags & 3) | 0x8000;            /* access mode, binary */
    if (flags & 0x008) f |= 0x0008;          /* O_APPEND */
    if (flags & 0x200) f |= 0x0100;          /* O_CREAT */
    if (flags & 0x400) f |= 0x0200;          /* O_TRUNC */
    if (flags & 0x800) f |= 0x0400;          /* O_EXCL */
    int writable = !(flags & 0x200) || (mode & 0200);
    return crt(_wopen(w, f, writable ? 0x180 : 0x100));
}

static MAC int m_close(int fd) { return crt(_close(fd)); }

static MAC long long m_read(int fd, void *buf, size_t n)
{
    return crt(_read(fd, buf, n > 0x40000000 ? 0x40000000 : (unsigned)n));
}

static MAC long long m_write(int fd, const void *buf, size_t n)
{
    return crt(_write(fd, buf, n > 0x40000000 ? 0x40000000 : (unsigned)n));
}

static MAC long long m_lseek(int fd, long long offset, int whence)
{
    long long r = _lseeki64(fd, offset, whence);
    if (r < 0)
        errno_from_crt();
    return r;
}

static MAC int m_fseek(FILE *f, long long o, int w)
{
    return crt(_fseeki64(f, o, w) ? -1 : 0);
}
static MAC long long m_ftell(FILE *f) { return _ftelli64(f); }
static MAC void m_rewind(FILE *f) { _fseeki64(f, 0, 0); clearerr(f); }
static MAC int m_feof(FILE *f) { return feof(f); }
static MAC int m_ferror(FILE *f) { return ferror(f); }
static MAC void m_clearerr(FILE *f) { clearerr(f); }
static MAC int m_getc(FILE *f) { return fgetc(f); }
static MAC int m_putc(int c, FILE *f) { return fputc(c, f); }
static MAC int m_ungetc(int c, FILE *f) { return ungetc(c, f); }
static MAC int m_fileno(FILE *f) { return _fileno(f); }
static MAC int m_isatty(int fd) { return _isatty(fd) != 0; }

/* ---- stat ------------------------------------------------------------ */

struct mac_time { long long sec, nsec; };
struct mac_stat {
    int32_t dev;
    uint16_t mode, nlink;
    uint64_t ino;
    uint32_t uid, gid;
    int32_t rdev;
    struct mac_time atime, mtime, ctime, birthtime;
    long long size, blocks;
    int32_t blksize;
    uint32_t flags, gen;
    int32_t spare;
    long long spare2[2];
};
_Static_assert(sizeof(struct mac_stat) == 144, "macOS struct stat");

/* Windows counts 100ns units from 1601; macOS counts seconds from 1970. */
static struct mac_time unix_time(filetime t)
{
    long long v = (long long)(((uint64_t)t.high << 32) | t.low)
                  - 116444736000000000ll;
    struct mac_time r = {v / 10000000, (v % 10000000) * 100};
    return r;
}

static int stat_handle(void *handle, struct mac_stat *st)
{
    memset(st, 0, sizeof *st);
    st->nlink = 1;
    st->blksize = 4096;
    uint32_t type = GetFileType(handle);
    if (type != 1) {                              /* console or pipe */
        st->mode = type == 2 ? 0020620 : 0010600;
        return 0;
    }
    struct file_info info;
    if (!GetFileInformationByHandle(handle, &info))
        return win(0);
    int dir = info.attributes & 0x10, readonly = info.attributes & 1;
    st->mode = dir ? 0040755 : readonly ? 0100444 : 0100644;
    st->dev = (int32_t)info.volume;
    st->ino = ((uint64_t)info.index_high << 32) | info.index_low;
    st->nlink = (uint16_t)info.links;
    st->size = dir ? 0 : (long long)(((uint64_t)info.size_high << 32)
                                     | info.size_low);
    st->blocks = (st->size + 511) / 512;
    st->atime = unix_time(info.accessed);
    st->mtime = st->ctime = unix_time(info.written);
    st->birthtime = unix_time(info.created);
    return 0;
}

static MAC int m_stat(const char *path, struct mac_stat *st)
{
    WIDE(w, path) return -1;
    /* Attribute access only; BACKUP_SEMANTICS allows directories. */
    void *h = CreateFileW(w, 0x80, 7, 0, 3, 0x02000000, 0);
    if (h == (void *)-1)
        return win(0);
    int r = stat_handle(h, st);
    CloseHandle(h);
    return r;
}

static MAC int m_fstat(int fd, struct mac_stat *st)
{
    intptr_t h = _get_osfhandle(fd);
    if (h == -1) {
        mac_errno = 9; /* EBADF */
        return -1;
    }
    return stat_handle((void *)h, st);
}

static MAC int m_access(const char *path, int mode)
{
    WIDE(w, path) return -1;
    uint32_t a = GetFileAttributesW(w);
    if (a == 0xffffffffu)
        return win(0);
    if ((mode & 2) && (a & 1) && !(a & 0x10)) {
        mac_errno = 13;
        return -1;
    }
    return 0;
}

/* ---- directories ----------------------------------------------------- */

struct mac_dirent {
    uint64_t ino, seekoff;
    uint16_t reclen, namlen;
    uint8_t type;
    char name[1024];
};

struct mac_dir {
    void *handle;
    int pending;           /* data holds an entry not yet returned */
    struct find_data data;
    struct mac_dirent entry;
};

static MAC struct mac_dir *m_opendir(const char *path)
{
    wchar_t w[PATH_CHARS + 2];
    if (!widen(path, w))
        return 0;
    size_t n = 0;
    while (w[n])
        n++;
    if (n && w[n - 1] != '/' && w[n - 1] != '\\')
        w[n++] = '\\';
    w[n++] = '*';
    w[n] = 0;
    struct mac_dir *d = calloc(1, sizeof *d);
    if (!d) {
        mac_errno = 12;
        return 0;
    }
    d->handle = FindFirstFileW(w, &d->data);
    if (d->handle == (void *)-1) {
        errno_from_windows();
        free(d);
        return 0;
    }
    d->pending = 1;
    return d;
}

static MAC struct mac_dirent *m_readdir(struct mac_dir *d)
{
    if (!d->pending && !FindNextFileW(d->handle, &d->data))
        return 0;
    d->pending = 0;
    struct mac_dirent *e = &d->entry;
    int n = WideCharToMultiByte(65001, 0, d->data.name, -1, e->name,
                                sizeof e->name, 0, 0);
    e->namlen = (uint16_t)(n ? n - 1 : 0);
    e->type = d->data.attributes & 0x10 ? 4 /* DT_DIR */ : 8 /* DT_REG */;
    e->ino = 1;            /* not known here; 0 would mean "deleted" */
    e->reclen = sizeof *e;
    return e;
}

static MAC int m_closedir(struct mac_dir *d)
{
    FindClose(d->handle);
    free(d);
    return 0;
}

static MAC int m_mkdir(const char *path, int mode)
{
    (void)mode;
    WIDE(w, path) return -1;
    return win(CreateDirectoryW(w, 0));
}

static MAC int m_rmdir(const char *path)
{
    WIDE(w, path) return -1;
    return win(RemoveDirectoryW(w));
}

static MAC int m_unlink(const char *path)
{
    WIDE(w, path) return -1;
    return win(DeleteFileW(w));
}

static MAC int m_remove(const char *path)
{
    WIDE(w, path) return -1;
    uint32_t a = GetFileAttributesW(w);
    int dir = a != 0xffffffffu && (a & 0x10);
    return win(dir ? RemoveDirectoryW(w) : DeleteFileW(w));
}

static MAC int m_rename(const char *from, const char *to)
{
    WIDE(a, from) return -1;
    WIDE(b, to) return -1;
    return win(MoveFileExW(a, b, 1 /* replace, as macOS does */));
}

static MAC int m_chdir(const char *path)
{
    WIDE(w, path) return -1;
    return win(SetCurrentDirectoryW(w));
}

static MAC char *m_getcwd(char *buf, size_t size)
{
    wchar_t w[PATH_CHARS];
    char path[PATH_CHARS * 3];
    uint32_t n = GetCurrentDirectoryW(PATH_CHARS, w);
    if (!n || n >= PATH_CHARS ||
        !WideCharToMultiByte(65001, 0, w, -1, path, sizeof path, 0, 0)) {
        mac_errno = 34;
        return 0;
    }
    for (char *p = path; *p; p++)
        if (*p == '\\')
            *p = '/';
    size_t length = strlen(path) + 1;
    if (!buf) {
        if (!size)
            size = length;
        buf = length <= size ? malloc(size) : 0;
    }
    if (!buf || length > size) {
        mac_errno = 34; /* ERANGE */
        return 0;
    }
    return memcpy(buf, path, length);
}

/* ---- errors ---------------------------------------------------------- */

static const char *error_text(int e)
{
    static const char *text[] = {
        "Undefined error: 0", "Operation not permitted",
        "No such file or directory", "No such process",
        "Interrupted system call", "Input/output error",
        "Device not configured", "Argument list too long",
        "Exec format error", "Bad file descriptor", "No child processes",
        "Resource deadlock avoided", "Cannot allocate memory",
        "Permission denied", "Bad address", "Block device required",
        "Resource busy", "File exists", "Cross-device link",
        "Operation not supported by device", "Not a directory",
        "Is a directory", "Invalid argument", "Too many open files in system",
        "Too many open files", "Inappropriate ioctl for device",
        "Text file busy", "File too large", "No space left on device",
        "Illegal seek", "Read-only file system", "Too many links",
        "Broken pipe", "Numerical argument out of domain",
        "Result too large", "Resource temporarily unavailable",
    };
    if (e >= 0 && e < (int)(sizeof text / sizeof *text))
        return text[e];
    if (e == 63) return "File name too long";
    if (e == 66) return "Directory not empty";
    return "Unknown error";
}

static MAC int *m_error(void) { return &mac_errno; }
static MAC const char *m_strerror(int e) { return error_text(e); }

static MAC void m_perror(const char *prefix)
{
    FILE *err = (FILE *)((char *)__iob_func() + 96);
    if (prefix && *prefix) {
        fputs(prefix, err);
        fputs(": ", err);
    }
    fputs(error_text(mac_errno), err);
    fputc('\n', err);
}

#define E(name) {"_" #name, (void *)m_##name}
const struct export file_exports[] = {
    E(fopen), E(open), E(close), E(read), E(write), E(lseek), E(fseek),
    E(ftell), E(rewind), E(feof), E(ferror), E(clearerr), E(getc), E(putc),
    E(ungetc), E(fileno), E(isatty), E(access), E(mkdir), E(rmdir),
    E(unlink), E(remove), E(rename), E(chdir), E(getcwd), E(closedir),
    E(strerror), E(perror),
    {"___error", (void *)m_error},
    {"_fseeko", (void *)m_fseek},
    {"_ftello", (void *)m_ftell},
    {"_stat$INODE64", (void *)m_stat},
    {"_lstat$INODE64", (void *)m_stat},   /* links are followed */
    {"_fstat$INODE64", (void *)m_fstat},
    {"_opendir$INODE64", (void *)m_opendir},
    {"_readdir$INODE64", (void *)m_readdir},
    {0, 0},
};
