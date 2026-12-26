#include <stdio.h>
#include <sys/time.h>
#include <time.h>
#include <unistd.h>

int main(void)
{
    time_t fixed = 1700000000;
    char buf[200];
    struct tm utc = *gmtime(&fixed);
    strftime(buf, sizeof buf, "%Y-%m-%d %H:%M:%S %A %a %B %b %j", &utc);
    printf("%s\n", buf);
    strftime(buf, sizeof buf, "%F|%T|%D|%R|%e|%I %p|%y %C|%h|%%|%c|%x %X", &utc);
    printf("%s\n", buf);
    struct tm local = *localtime(&fixed);
    strftime(buf, sizeof buf, "%F %T %z", &local);
    printf("local %s offset=%ld\n", buf, local.tm_gmtoff);
    printf("mktime back: %d\n", mktime(&local) == fixed);
    printf("difftime %.0f\n", difftime(fixed + 60, fixed));
    printf("small buffer %zu\n", strftime(buf, 4, "%Y-%m", &utc));

    struct timeval tv;
    struct timespec a, b, pause = {0, 20000000};
    gettimeofday(&tv, NULL);
    printf("clocks agree %d\n", tv.tv_sec - time(NULL) <= 1 &&
           time(NULL) - tv.tv_sec <= 1);
    clock_gettime(CLOCK_MONOTONIC, &a);
    usleep(20000);
    nanosleep(&pause, NULL);
    sleep(0);
    clock_gettime(CLOCK_MONOTONIC, &b);
    double ms = (b.tv_sec - a.tv_sec) * 1e3 + (b.tv_nsec - a.tv_nsec) / 1e6;
    printf("slept long enough %d\n", ms >= 35);
    printf("clock ok %d\n", clock() >= 0);
    return 0;
}
