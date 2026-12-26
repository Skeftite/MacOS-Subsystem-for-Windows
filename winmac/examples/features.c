#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static const char *names[] = {"pear", "apple", "fig"};  /* needs rebasing */

static int compare(const void *a, const void *b)
{
    return strcmp(*(char *const *)a, *(char *const *)b);
}

__attribute__((constructor)) static void before_main(void)
{
    puts("constructor ran");
}

int main(void)
{
    qsort(names, 3, sizeof names[0], compare);
    printf("sorted: %s %s %s\n", names[0], names[1], names[2]);
    long big = 1234567890123L;
    printf("long=%ld hex=%#lx size=%zu neg=%d\n", big, big, sizeof big, -7);
    printf("float=%.3f wide=[%8.2f] left=[%-6s] star=[%*d]\n",
           3.14159, -2.5, "ab", 5, 42);
    printf("many: %d %d %d %d %d %d %d %d\n", 1, 2, 3, 4, 5, 6, 7, 8);
    char buf[16];
    int n = snprintf(buf, sizeof buf, "%s", "this string is too long to fit");
    printf("snprintf=%d [%s]\n", n, buf);

    FILE *f = fopen("msw-test.txt", "w");
    if (!f)
        return 1;
    fprintf(f, "written by %s\n", "a Mac program");
    fclose(f);
    char line[64] = "";
    f = fopen("msw-test.txt", "r");
    fgets(line, sizeof line, f);
    fclose(f);
    remove("msw-test.txt");
    fputs(line, stdout);
    fprintf(stderr, "to stderr\n");
    return 0;
}
