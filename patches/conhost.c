/* Added to Wine's console, conhost.exe: understand escape sequences.
 *
 * Wine takes the characters of a sequence such as ESC[93m for text. In a
 * terminal the colours come out right, but the console then thinks the cursor
 * is further right than it is: what you type in PowerShell is drawn over the
 * prompt, and long lines break too early.
 *
 * This replaces the calls to write_console. Text still goes there; sequences
 * go straight to the terminal, and the console's own cursor and cells follow
 * what they do. Only programs that ask for escape sequences
 * (ENABLE_VIRTUAL_TERMINAL_PROCESSING) are affected.
 *
 * build_conhost.py turns this into CONSOLE_PATCHES in mswlib/wine.py.
 */
typedef unsigned short W;
typedef unsigned int D;
typedef __SIZE_TYPE__ S;

struct cell { W ch, attr; };
struct rect { int left, top, right, bottom; };

struct buffer                   /* struct screen_buffer */
{
    char *console;
    D id, mode, width, height, cursor_size, visible, x, y;
    W attr, popup;
    D max_width, max_height;
    struct cell *data;
    D colors[16];
    struct rect win;
};

/* struct console */
#define ACTIVE(c)   (*(struct buffer **)((c) + 0x10))
#define OUTPUT(c)   (*(void **)((c) + 0x120))
#define TTY_X(c)    (*(D *)((c) + 0x1130))
#define TTY_Y(c)    (*(D *)((c) + 0x1134))

/* conhost.exe of Wine 11.23 */
#define update_output   ((void (*)(struct buffer *, struct rect *))(image + 0x8450))
#define set_tty_cursor  ((void (*)(char *, D, D))(image + 0x83a0))  /* _relative */
#define tty_write       ((void (*)(char *, const char *, S))(image + 0x8760))
#define write_console   ((int (*)(struct buffer *, const W *, S))(image + 0xa940))

/* In unused space after .data: a sequence can be split between writes. */
struct state { D kind, len, x, y; char text[1000]; };
enum { TEXT, ESCAPE, CSI, STRING, STRING_ESCAPE };

#define INLINE static inline __attribute__((always_inline))

INLINE D least( D a, D b ) { return a < b ? a : b; }

INLINE
void erase( char *image, struct buffer *b, D from, D to )
{
    struct rect r = { 0, from / b->width, b->width - 1, (to - 1) / b->width };
    if (from >= to) return;
    for (; from < to; from++) { b->data[from].ch = ' '; b->data[from].attr = b->attr; }
    if (!OUTPUT( b->console )) update_output( b, &r );
}

INLINE
void finish( char *image, struct buffer *b, struct state *s, D *visible )
{
    char *c = b->console, last = s->text[s->len - 1];
    int tty = OUTPUT( c ) && ACTIVE( c ) == b;
    D n[2] = { 0, 0 }, count = 0, i, x, y, w = b->width, h = b->height;
    D one, at, row, top = b->win.top;

    if (s->len > sizeof(s->text)) return;       /* too long: leave it out */
    if (s->kind == CSI && s->text[2] != '?' && s->text[2] != '>')
    {
        for (i = 2; i < s->len - 1; i++)
        {
            char ch = s->text[i];
            if (ch == ';') count++;
            else if (ch >= '0' && ch <= '9' && count < 2)
                n[count] = least( n[count] * 10 + ch - '0', 9999 );
        }
    }
    else if (s->kind == CSI)
    {
        if (s->len == 6 && s->text[3] == '2' && s->text[4] == '5')
        {
            if (last == 'h') *visible = 1;
            if (last == 'l') *visible = 0;
            return;
        }
        last = 0;
    }
    else if (s->kind == ESCAPE)
    {
        if (s->len != 2) last = 0;
        else if (last == '7') last = 's';
        else if (last == '8') last = 'u';
        else last = 0;
    }
    else last = 0;

    if (last == 'm') goto send;                 /* colours: the usual case */

    x = least( b->x, w - 1 );
    y = b->y;
    one = n[0] ? n[0] : 1;
    switch (last)
    {
    case 'A': y -= least( y, one ); goto move;
    case 'B': y = least( y + one, h - 1 ); goto move;
    case 'C': x = least( x + one, w - 1 ); goto move;
    case 'D': x -= least( x, one ); goto move;
    case 'E': x = 0; y = least( y + one, h - 1 ); goto move;
    case 'F': x = 0; y -= least( y, one ); goto move;
    case 'G': x = least( one, w ) - 1; goto move;
    case 's': s->x = x; s->y = y; return;
    case 'u': x = least( s->x, w - 1 ); y = least( s->y, h - 1 ); goto move;
    case 'H':
    case 'f':
        x = least( n[1] ? n[1] : 1, w ) - 1;
        /* fall through */
    case 'd':
        y = least( top + one, h ) - 1;
        if (tty) tty_write( c, s->text, s->len );
        if (tty) { TTY_X( c ) = x; TTY_Y( c ) = y; }
        b->x = x;
        b->y = y;
        return;
    }

    if (tty) set_tty_cursor( c, b->x, y );
    row = y * w;
    at = row + x;
    switch (last)
    {
    case 'J':
        if (n[0] <= 2) erase( image, b, n[0] ? top * w : at,
                              n[0] == 1 ? at + 1 : h * w );
        break;
    case 'K':
        if (n[0] <= 2) erase( image, b, n[0] ? row : at,
                              n[0] == 1 ? at + 1 : row + w );
        break;
    case 'X': erase( image, b, at, least( at + one, row + w )); break;
    }
send:
    if (tty) tty_write( c, s->text, s->len );
    return;
move:
    b->x = x;
    b->y = y;
    if (tty) set_tty_cursor( c, x, y );
}

/* build_conhost.py passes the address of conhost.exe as the last argument.
 * Everything is inlined here, so that the code needs no relocations. */
int write_escapes( struct buffer *b, const W *text, S len, char *image )
{
    struct state *s = (struct state *)(image + 0x19800);
    D visible = b->visible;
    S i = 0, start;

    if ((b->mode & 5) != 5)     /* processed output, escape sequences */
    {
        s->kind = TEXT;
        return write_console( b, text, len );
    }
    b->visible = 0;             /* keep the cursor hidden until the end */
    while (i < len)
    {
        W ch = text[i];
        int done = 0;

        if (s->kind == TEXT)
        {
            for (start = i; i < len && text[i] != 0x1b; i++) ;
            if (i > start) write_console( b, text + start, i - start );
            if (i == len) break;
            i++;
            s->kind = ESCAPE;
            s->text[0] = 0x1b;
            s->len = 1;
            continue;
        }
        if (s->kind < STRING && (ch < ' ' || ch > '~'))
        {
            s->kind = TEXT;     /* not a sequence after all */
            continue;
        }
        i++;
        /* UTF-8; one byte more than fits marks a sequence as too long. */
#define ADD(v) do { if (s->len < sizeof(s->text)) s->text[s->len] = (v); \
                    if (s->len <= sizeof(s->text)) s->len++; } while (0)
        if (ch < 0x80) ADD( ch );
        else if (ch < 0x800) { ADD( 0xc0 | ch >> 6 ); ADD( 0x80 | (ch & 63) ); }
        else if ((ch & 0xf800) == 0xd800) ADD( '?' );
        else
        {
            ADD( 0xe0 | ch >> 12 );
            ADD( 0x80 | (ch >> 6 & 63) );
            ADD( 0x80 | (ch & 63) );
        }
        if (s->kind == ESCAPE)
        {
            if (ch == '[' && s->len == 2) s->kind = CSI;
            else if ((ch == ']' || ch == 'P' || ch == '_' || ch == '^' || ch == 'X')
                     && s->len == 2) s->kind = STRING;
            else done = ch >= '0';
        }
        else if (s->kind == CSI) done = ch >= '@';
        else if (s->kind == STRING_ESCAPE) done = 1;
        else if (ch == 7) done = 1;
        else if (ch == 0x1b) s->kind = STRING_ESCAPE;

        if (done)
        {
            if (s->len <= sizeof(s->text)) finish( image, b, s, &visible );
            s->kind = TEXT;
        }
    }
    b->visible = visible;
    return write_console( b, text, 0 );     /* show the cursor, flush */
}
