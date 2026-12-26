/* msw.exe: load an x86_64 Mach-O program into this process and run it. */
#include "win.h"
#include "libsystem.h"

#define MH_MAGIC_64 0xfeedfacfu
#define FAT_MAGIC 0xcafebabeu
#define CPU_X86_64 0x01000007u
#define MH_EXECUTE 2

#define LC_SEGMENT_64 0x19
#define LC_DYLD_INFO 0x22
#define LC_DYLD_INFO_ONLY 0x80000022u
#define LC_MAIN 0x80000028u
#define LC_DYLD_CHAINED_FIXUPS 0x80000034u

struct header { uint32_t magic, cpu, sub, type, ncmds, cmdsize, flags, pad; };
struct command { uint32_t cmd, size; };
struct segment {
    uint32_t cmd, size;
    char name[16];
    uint64_t vmaddr, vmsize, fileoff, filesize;
    uint32_t maxprot, initprot, nsects, flags;
};
struct section {
    char sectname[16], segname[16];
    uint64_t addr, size;
    uint32_t offset, align, reloff, nreloc, flags, r1, r2, r3;
};

static uint8_t *file;       /* the program on disk, x86_64 slice only */
static size_t file_size;
static uint8_t *image;      /* where it is loaded */
static uint64_t image_base; /* where it was linked */
static uint64_t image_size;
static struct segment *segments[32];
static int nsegments;
static int missing;

static void die(const char *message)
{
    fprintf((FILE *)((char *)__iob_func() + 96), "msw: %s\n", message);
    exit(126);
}

/* Every offset comes from the file, so check before using it. */
static void *at(uint64_t offset, uint64_t size)
{
    if (offset > file_size || size > file_size - offset)
        die("damaged Mach-O file");
    return file + offset;
}

static void *loaded(uint64_t offset, uint64_t size)
{
    if (offset > image_size || size > image_size - offset)
        die("damaged Mach-O file (address outside the program)");
    return image + offset;
}

static const char *string_at(uint64_t offset)
{
    const char *s = at(offset, 1);
    for (uint64_t i = offset; i < file_size; i++)
        if (!file[i])
            return s;
    die("damaged Mach-O file");
    return 0;
}

static uint32_t swap(uint32_t v) { return __builtin_bswap32(v); }

static void read_file(const char *path)
{
    FILE *f = open_utf8(path, "rb");
    if (!f)
        die("cannot open the program");
    size_t cap = 1 << 16, n;
    uint8_t *data = malloc(cap);
    size_t length = 0;
    while (data && (n = fread(data + length, 1, cap - length, f)) > 0) {
        length += n;
        if (length == cap)
            data = realloc(data, cap *= 2);
    }
    fclose(f);
    if (!data)
        die("out of memory");
    file = data;
    file_size = length;

    /* Universal ("fat") files hold one program per CPU, in big-endian. */
    uint32_t *fat = at(0, 8);
    if (swap(fat[0]) != FAT_MAGIC)
        return;
    uint32_t count = swap(fat[1]);
    for (uint32_t i = 0; i < count && i < 32; i++) {
        uint32_t *arch = at(8 + 20ull * i, 20);
        if (swap(arch[0]) == CPU_X86_64) {
            uint32_t offset = swap(arch[2]), size = swap(arch[3]);
            file = at(offset, size);
            file_size = size;
            return;
        }
    }
    die("this universal program has no x86_64 version");
}

static void map_segments(void)
{
    uint64_t low = ~0ull, high = 0;
    for (int i = 0; i < nsegments; i++) {
        struct segment *s = segments[i];
        if (!s->initprot) /* __PAGEZERO */
            continue;
        if (s->vmaddr + s->vmsize < s->vmaddr || s->filesize > s->vmsize)
            die("damaged Mach-O segment");
        if (s->vmaddr < low) low = s->vmaddr;
        if (s->vmaddr + s->vmsize > high) high = s->vmaddr + s->vmsize;
    }
    if (high <= low || high - low > (1ull << 31))
        die("unreasonable program size");
    image_base = low;
    image_size = high - low;
    image = VirtualAlloc(0, image_size, 0x3000 /* commit|reserve */, 0x04);
    if (!image)
        die("out of memory");
    for (int i = 0; i < nsegments; i++) {
        struct segment *s = segments[i];
        if (s->initprot)
            memcpy(loaded(s->vmaddr - low, s->filesize),
                   at(s->fileoff, s->filesize), s->filesize);
    }
}

static void protect_segments(void)
{
    for (int i = 0; i < nsegments; i++) {
        struct segment *s = segments[i];
        if (!s->initprot || !s->vmsize)
            continue;
        uint32_t prot = s->initprot & 4 ? 0x20   /* execute + read */
                      : s->initprot & 2 ? 0x04   /* read + write */
                      : 0x02;                    /* read */
        uint32_t old;
        if (!VirtualProtect(loaded(s->vmaddr - image_base, s->vmsize),
                            s->vmsize, prot, &old))
            die("cannot protect memory");
    }
    FlushInstructionCache(GetCurrentProcess(), image, image_size);
}

static uint64_t resolve(const char *name, int weak)
{
    void *address = libsystem_lookup(name);
    if (!address && !weak) {
        fprintf((FILE *)((char *)__iob_func() + 96),
                "msw: missing macOS function %s\n", name);
        missing++;
    }
    return (uint64_t)address;
}

/* ---- modern binaries: chained fixups --------------------------------- */

struct fixups_header {
    uint32_t version, starts, imports, symbols, count, format, symbols_format;
};

static void chained_fixups(uint32_t offset, uint32_t size)
{
    struct fixups_header *h = at(offset, size < sizeof *h ? sizeof *h : size);
    if (h->symbols_format != 0 || h->format < 1 || h->format > 3 ||
        h->count > (1u << 20))
        die("unsupported import format");
    uint32_t entry = h->format == 1 ? 4 : h->format == 2 ? 8 : 16;
    uint64_t *targets = calloc(h->count + 1, 8);
    for (uint32_t i = 0; i < h->count; i++) {
        uint8_t *p = at((uint64_t)offset + h->imports + (uint64_t)i * entry,
                        entry);
        uint64_t raw = h->format == 3 ? *(uint64_t *)p : *(uint32_t *)p;
        uint64_t name = h->format == 3 ? raw >> 32 : raw >> 9;
        int weak = h->format == 3 ? (raw >> 16) & 1 : (raw >> 8) & 1;
        int64_t addend = h->format == 2 ? *(int32_t *)(p + 4)
                       : h->format == 3 ? *(int64_t *)(p + 8) : 0;
        uint64_t address = resolve(
            string_at((uint64_t)offset + h->symbols + name), weak);
        targets[i] = address ? address + addend : 0;
    }
    if (missing)
        return;

    uint32_t *nsegs = at((uint64_t)offset + h->starts, 4);
    uint32_t *offsets = at((uint64_t)offset + h->starts + 4, 4ull * *nsegs);
    for (uint32_t s = 0; s < *nsegs; s++) {
        if (!offsets[s])
            continue;
        uint64_t where = (uint64_t)offset + h->starts + offsets[s];
        uint8_t *p = at(where, 22);
        uint16_t page_size = *(uint16_t *)(p + 4);
        uint16_t format = *(uint16_t *)(p + 6);
        uint64_t segment_offset = *(uint64_t *)(p + 8);
        uint16_t pages = *(uint16_t *)(p + 20);
        uint16_t *starts = at(where + 22, 2ull * pages);
        if (format != 2 && format != 6)
            die("unsupported pointer format");
        for (uint32_t page = 0; page < pages; page++) {
            if (starts[page] == 0xffff)
                continue;
            uint64_t pos = segment_offset + (uint64_t)page * page_size
                           + starts[page];
            for (;;) {
                uint64_t *slot = loaded(pos, 8), raw = *slot;
                uint32_t next = (raw >> 51) & 0xfff;
                if (raw >> 63) { /* import */
                    uint32_t index = raw & 0xffffff;
                    if (index >= h->count)
                        die("damaged import table");
                    *slot = targets[index] + ((raw >> 24) & 0xff);
                } else {         /* pointer within the program */
                    uint64_t target = raw & 0xfffffffffull;
                    uint64_t high8 = (raw >> 36) & 0xff;
                    if (format == 2)
                        target -= image_base;
                    *slot = ((uint64_t)image + target) | (high8 << 56);
                }
                if (!next)
                    break;
                pos += next * 4;
            }
        }
    }
    free(targets);
}

/* ---- older binaries: dyld opcodes ------------------------------------ */

static uint64_t uleb(const uint8_t **p, const uint8_t *end)
{
    uint64_t value = 0;
    for (int shift = 0; *p < end && shift < 64; shift += 7) {
        uint8_t byte = *(*p)++;
        value |= (uint64_t)(byte & 0x7f) << shift;
        if (!(byte & 0x80))
            break;
    }
    return value;
}

static uint64_t segment_address(int index)
{
    if (index >= nsegments)
        die("damaged fixup table");
    return segments[index]->vmaddr - image_base;
}

static void rebase(uint32_t offset, uint32_t size)
{
    const uint8_t *p = at(offset, size), *end = p + size;
    uint64_t pos = 0, slide = (uint64_t)image - image_base;
    while (p < end) {
        uint8_t byte = *p++, imm = byte & 15;
        uint64_t count = 0, skip = 0;
        switch (byte >> 4) {
        case 0: return;
        case 1: break; /* type: always a pointer on x86_64 */
        case 2: pos = segment_address(imm) + uleb(&p, end); break;
        case 3: pos += uleb(&p, end); break;
        case 4: pos += imm * 8; break;
        case 5: count = imm; break;
        case 6: count = uleb(&p, end); break;
        case 7: count = 1; skip = uleb(&p, end); break;
        case 8: count = uleb(&p, end); skip = uleb(&p, end); break;
        default: die("unknown rebase opcode");
        }
        while (count--) {
            *(uint64_t *)loaded(pos, 8) += slide;
            pos += 8 + skip;
        }
    }
}

static void bind(uint32_t offset, uint32_t size, int lazy)
{
    const uint8_t *p = at(offset, size), *end = p + size;
    uint64_t pos = 0;
    int64_t addend = 0;
    const char *name = 0;
    int weak = 0;
    while (p < end) {
        uint8_t byte = *p++, imm = byte & 15;
        uint64_t count = 0, skip = 0;
        switch (byte >> 4) {
        case 0: if (!lazy) return; break;
        case 1: case 3: break;          /* which library: we only have one */
        case 2: uleb(&p, end); break;
        case 4:
            weak = imm & 1;
            name = (const char *)p;
            while (p < end && *p) p++;
            if (p == end) die("damaged bind table");
            p++;
            break;
        case 5: break;
        case 6: { /* signed LEB128 */
            int shift = 0;
            uint8_t b = 0;
            addend = 0;
            while (p < end && shift < 64) {
                b = *p++;
                addend |= (uint64_t)(b & 0x7f) << shift;
                shift += 7;
                if (!(b & 0x80)) break;
            }
            if (shift < 64 && (b & 0x40))
                addend |= ~0ull << shift;
            break;
        }
        case 7: pos = segment_address(imm) + uleb(&p, end); break;
        case 8: pos += uleb(&p, end); break;
        case 9: count = 1; break;
        case 10: count = 1; skip = uleb(&p, end); break;
        case 11: count = 1; skip = imm * 8ull; break;
        case 12: count = uleb(&p, end); skip = uleb(&p, end); break;
        default: die("unknown bind opcode");
        }
        while (count--) {
            if (!name) die("damaged bind table");
            uint64_t address = resolve(name, weak);
            *(uint64_t *)loaded(pos, 8) = address ? address + addend : 0;
            pos += 8 + skip;
        }
    }
}

/* ---- run ------------------------------------------------------------- */

typedef MAC int (*entry_fn)(int, char **, char **, char **);
typedef MAC void (*init_fn)(int, char **, char **, char **);

static void run_initializers(int argc, char **argv, char **envp, char **apple)
{
    for (int i = 0; i < nsegments; i++) {
        struct section *sect = (struct section *)(segments[i] + 1);
        for (uint32_t j = 0; j < segments[i]->nsects; j++, sect++) {
            uint32_t type = sect->flags & 0xff;
            if (type >= 0x11 && type <= 0x15)
                die("thread-local variables are not supported yet");
            if (type != 0x9 && type != 0x16)
                continue;
            uint8_t *data = loaded(sect->addr - image_base, sect->size);
            size_t width = type == 0x9 ? 8 : 4;
            for (uint64_t k = 0; k + width <= sect->size; k += width) {
                init_fn init = type == 0x9
                    ? (init_fn) * (uint64_t *)(data + k)
                    : (init_fn)loaded(*(uint32_t *)(data + k), 1);
                init(argc, argv, envp, apple);
            }
        }
    }
}

static int load_and_run(int argc, char **argv, char **envp)
{
    read_file(argv[0]);
    struct header *h = at(0, sizeof *h);
    if (h->magic != MH_MAGIC_64)
        die("not a 64-bit Mac program");
    if (h->cpu != CPU_X86_64)
        die("only x86_64 Mac programs can run (this one is for another CPU)");
    if (h->type != MH_EXECUTE)
        die("not an executable");

    uint32_t *info = 0, *chain = 0;
    uint64_t entry_offset = 0;
    uint64_t pos = sizeof *h;
    for (uint32_t i = 0; i < h->ncmds; i++) {
        struct command *c = at(pos, sizeof *c);
        if (c->size < sizeof *c)
            die("damaged load command");
        at(pos, c->size);
        if (c->cmd == LC_SEGMENT_64) {
            struct segment *s = (struct segment *)c;
            if (nsegments == 32 || c->size < sizeof *s ||
                s->nsects > (c->size - sizeof *s) / sizeof(struct section))
                die("damaged segment");
            segments[nsegments++] = s;
        } else if (c->cmd == LC_MAIN && c->size >= 24) {
            entry_offset = *(uint64_t *)(c + 1);
        } else if ((c->cmd == LC_DYLD_INFO || c->cmd == LC_DYLD_INFO_ONLY) &&
                   c->size >= 48) {
            info = (uint32_t *)(c + 1);
        } else if (c->cmd == LC_DYLD_CHAINED_FIXUPS && c->size >= 16) {
            chain = (uint32_t *)(c + 1);
        }
        pos += c->size;
    }
    if (!entry_offset)
        die("no entry point (very old program?)");

    libsystem_init();
    mac_environment = envp;
    map_segments();
    if (chain)
        chained_fixups(chain[0], chain[1]);
    if (info) {
        rebase(info[0], info[1]);
        bind(info[2], info[3], 0);
        bind(info[6], info[7], 1); /* lazy symbols, bound up front */
    }
    if (missing)
        die("this program needs functions MSW does not have yet");
    protect_segments();

    char *apple[] = {argv[0], 0};
    run_initializers(argc, argv, envp, apple);
    entry_fn entry = (entry_fn)loaded(entry_offset, 1);
    return entry(argc, argv, envp, apple);
}

static char *utf8(const wchar_t *w)
{
    int n = WideCharToMultiByte(65001, 0, w, -1, 0, 0, 0, 0);
    char *s = malloc(n);
    if (!s || !WideCharToMultiByte(65001, 0, w, -1, s, n, 0, 0))
        die("cannot read the command line");
    return s;
}

static char **utf8_list(wchar_t **list)
{
    int n = 0;
    while (list[n])
        n++;
    char **out = calloc(n + 1, sizeof *out);
    for (int i = 0; i < n; i++)
        out[i] = utf8(list[i]);
    return out;
}

void start(void)
{
    int argc, new_mode = 0;
    wchar_t **argv, **envp;
    __wgetmainargs(&argc, &argv, &envp, 0, &new_mode);
    if (argc < 2)
        die("usage: msw.exe PROGRAM [ARGS...]");
    exit(load_and_run(argc - 1, utf8_list(argv + 1), utf8_list(envp)));
}
