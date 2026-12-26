#pragma once
#include "win.h"

void libsystem_init(void);
/* The address for a Mac symbol such as "_printf", or 0 if we lack it. */
void *libsystem_lookup(const char *name);

struct export { const char *name; void *address; };
extern const struct export file_exports[], time_exports[];

/* The errno Mac programs see. Set it from msvcrt or from Windows. */
extern int mac_errno;
void errno_from_crt(void);
void errno_from_windows(void);
FILE *open_utf8(const char *path, const char *mode);
extern char **mac_environment;
