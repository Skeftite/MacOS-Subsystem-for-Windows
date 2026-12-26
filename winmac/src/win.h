/* The few Windows and msvcrt declarations we need, so no SDK is required. */
#pragma once
#include <stdint.h>
#include <stddef.h>

/* Mac code passes arguments the System V way, Windows code does not. */
#define MAC __attribute__((sysv_abi))

typedef struct FILE FILE;

/* kernel32.dll */
typedef unsigned short wchar_t;
typedef struct { uint32_t low, high; } filetime;
struct file_info { uint32_t attributes; filetime created, accessed, written; uint32_t volume, size_high, size_low, links, index_high, index_low; };
struct find_data { uint32_t attributes; filetime created, accessed, written; uint32_t size_high, size_low, reserved0, reserved1; wchar_t name[260], short_name[14]; };
void *VirtualAlloc(void *, size_t, uint32_t, uint32_t);
int VirtualProtect(void *, size_t, uint32_t, uint32_t *);
int FlushInstructionCache(void *, const void *, size_t);
void *GetCurrentProcess(void);
int MultiByteToWideChar(uint32_t, uint32_t, const char *, int, wchar_t *, int);
int WideCharToMultiByte(uint32_t, uint32_t, const wchar_t *, int, char *, int, const char *, int *);
uint32_t GetLastError(void);
void *CreateFileW(const wchar_t *, uint32_t, uint32_t, void *, uint32_t, uint32_t, void *);
int CloseHandle(void *);
int GetFileInformationByHandle(void *, struct file_info *);
uint32_t GetFileType(void *);
uint32_t GetFileAttributesW(const wchar_t *);
void *FindFirstFileW(const wchar_t *, struct find_data *);
int FindNextFileW(void *, struct find_data *);
int FindClose(void *);
int CreateDirectoryW(const wchar_t *, void *);
int RemoveDirectoryW(const wchar_t *);
int DeleteFileW(const wchar_t *);
int MoveFileExW(const wchar_t *, const wchar_t *, uint32_t);
int SetCurrentDirectoryW(const wchar_t *);
uint32_t GetCurrentDirectoryW(uint32_t, wchar_t *);
void GetSystemTimeAsFileTime(filetime *);
int GetProcessTimes(void *, filetime *, filetime *, filetime *, filetime *);
int QueryPerformanceCounter(int64_t *);
int QueryPerformanceFrequency(int64_t *);
void Sleep(uint32_t);

/* msvcrt.dll */
int __wgetmainargs(int *, wchar_t ***, wchar_t ***, int, int *);
FILE *__iob_func(void);
int _setmode(int, int);
void exit(int);
void _exit(int);
void abort(void);
void *malloc(size_t);
void *calloc(size_t, size_t);
void *realloc(void *, size_t);
void free(void *);
void *memcpy(void *, const void *, size_t);
void *memmove(void *, const void *, size_t);
void *memset(void *, int, size_t);
int memcmp(const void *, const void *, size_t);
size_t strlen(const char *);
int strcmp(const char *, const char *);
int strncmp(const char *, const char *, size_t);
char *strcpy(char *, const char *);
char *strncpy(char *, const char *, size_t);
char *strcat(char *, const char *);
char *strchr(const char *, int);
char *strrchr(const char *, int);
char *strstr(const char *, const char *);
char *_strdup(const char *);
int atoi(const char *);
long long _strtoi64(const char *, char **, int);
unsigned long long _strtoui64(const char *, char **, int);
double strtod(const char *, char **);
int toupper(int);
int tolower(int);
int fclose(FILE *);
int fflush(FILE *);
size_t fread(void *, size_t, size_t, FILE *);
size_t fwrite(const void *, size_t, size_t, FILE *);
char *fgets(char *, int, FILE *);
int fgetc(FILE *);
int fputc(int, FILE *);
int fputs(const char *, FILE *);
int _snprintf(char *, size_t, const char *, ...);
int fprintf(FILE *, const char *, ...);
int *_errno(void);
FILE *_wfopen(const wchar_t *, const wchar_t *);
int _wopen(const wchar_t *, int, ...);
int _close(int);
int _read(int, void *, unsigned);
int _write(int, const void *, unsigned);
long long _lseeki64(int, long long, int);
int _isatty(int);
int _fileno(FILE *);
intptr_t _get_osfhandle(int);
int _fseeki64(FILE *, long long, int);
long long _ftelli64(FILE *);
int feof(FILE *);
int ferror(FILE *);
void clearerr(FILE *);
int ungetc(int, FILE *);
struct crt_tm { int sec, min, hour, mday, mon, year, wday, yday, isdst; };
struct crt_tm *_gmtime64(const long long *);
struct crt_tm *_localtime64(const long long *);
long long _mktime64(struct crt_tm *);
long long _mkgmtime64(struct crt_tm *);
