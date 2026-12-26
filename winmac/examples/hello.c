#include <stdio.h>
#include <stdlib.h>

int main(int argc, char **argv)
{
    printf("Hello from a Mac program\n");
    for (int i = 1; i < argc; i++)
        printf("arg %d: %s\n", i, argv[i]);
    return argc > 1 ? atoi(argv[1]) : 0;
}
