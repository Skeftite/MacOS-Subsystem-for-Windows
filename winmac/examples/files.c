/* File and directory calls, printing only things that are the same anywhere. */
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

static int by_name(const void *a, const void *b) { return strcmp(a, b); }

static void list(const char *path)
{
    DIR *d = opendir(path);
    if (!d) { perror("opendir"); return; }
    char names[16][256];
    int n = 0;
    struct dirent *e;
    while ((e = readdir(d)) && n < 16)
        if (e->d_name[0] != '.')
            snprintf(names[n++], 256, "%s%s", e->d_name,
                     e->d_type == DT_DIR ? "/" : "");
    closedir(d);
    qsort(names, n, 256, by_name);
    for (int i = 0; i < n; i++)
        printf("  %s\n", names[i]);
}

/* A frame far larger than a page needs Windows to grow the stack. */
__attribute__((noinline)) static int big_frame(int seed)
{
    volatile char space[300000];
    space[0] = seed;
    space[sizeof space - 1] = seed;
    return space[0] + space[sizeof space - 1];
}

int main(void)
{
    printf("big stack %d\n", big_frame(21));
    char start[1024], now[1024], buf[64] = "";
    struct stat st;
    if (!getcwd(start, sizeof start)) return 1;
    if (mkdir("msw-tmp", 0755)) { perror("mkdir"); return 1; }
    printf("mkdir again: %d %d %s\n", mkdir("msw-tmp", 0755), errno == EEXIST,
           strerror(errno));
    if (chdir("msw-tmp")) return 1;
    printf("cwd ends right: %d\n", getcwd(now, sizeof now) &&
           !strcmp(now + strlen(now) - 7, "msw-tmp"));

    int fd = open("a.txt", O_WRONLY | O_CREAT | O_EXCL, 0644);
    printf("write %zd\n", write(fd, "line one\nline two\n", 18));
    printf("fstat %d size=%lld regular=%d\n", fstat(fd, &st),
           (long long)st.st_size, S_ISREG(st.st_mode) != 0);
    close(fd);
    printf("excl: %d\n", open("a.txt", O_CREAT | O_EXCL | O_WRONLY, 0644));
    perror("excl");

    fd = open("a.txt", O_RDONLY);
    printf("seek %lld\n", (long long)lseek(fd, 5, SEEK_SET));
    printf("read %zd [%.3s]\n", read(fd, buf, 3), buf);
    close(fd);

    FILE *f = fopen("a.txt", "a+");
    fputs("line three\n", f);
    fseek(f, 0, SEEK_END);
    printf("ftell %ld\n", ftell(f));
    rewind(f);
    int lines = 0, c;
    while ((c = getc(f)) != EOF)
        lines += c == '\n';
    printf("lines %d eof=%d err=%d\n", lines, feof(f) != 0, ferror(f));
    fclose(f);

    mkdir("sub", 0755);
    f = fopen("b.txt", "w");
    fputs("b\n", f);
    fclose(f);
    printf("rename over: %d\n", rename("b.txt", "a.txt"));
    printf("stat %d size=%lld\n", stat("a.txt", &st), (long long)st.st_size);
    printf("dir %d\n", stat("sub", &st) == 0 && S_ISDIR(st.st_mode));
    printf("access %d %d\n", access("a.txt", R_OK), access("nope", F_OK));
    f = fopen("caf\xc3\xa9.txt", "w");
    printf("utf8 name %d\n", f != NULL);
    if (f) fclose(f);
    list(".");

    printf("rmdir non-empty: %d %d\n", (mkdir("sub/inner", 0755), rmdir("sub")),
           errno == ENOTEMPTY);
    rmdir("sub/inner");
    f = fopen("missing", "r");
    printf("missing %d %d %s\n", f == NULL, errno == ENOENT, strerror(errno));
    unlink("a.txt");
    remove("caf\xc3\xa9.txt");
    rmdir("sub");
    if (chdir(start)) return 1;
    printf("cleanup %d\n", rmdir("msw-tmp"));
    return 0;
}
