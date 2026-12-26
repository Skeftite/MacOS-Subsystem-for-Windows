# MSW for Windows — run Mac programs on Windows

A small Wine-style layer, in the spirit of the first WSL. There is no virtual
machine and no macOS: `msw.exe` loads a Mac program (Mach-O) into a Windows
process and supplies its own versions of the macOS functions it calls.

```
msw.exe hello world
```

It contains no Apple code.

## What works

- x86_64 command-line programs, including universal binaries that have an
  x86_64 slice
- Both current (chained fixups) and older (dyld opcodes) binaries
- C library functions for:
  - text and memory: `printf` family, strings, `qsort`
  - files: `fopen` and friends, `open`/`read`/`write`/`lseek`, `stat`,
    `access`, `rename`, `unlink`
  - directories: `opendir`/`readdir`, `mkdir`, `rmdir`, `chdir`, `getcwd`
  - time: `time`, `gettimeofday`, `clock_gettime`, `localtime`, `mktime`,
    `strftime` (English only), `sleep`, `nanosleep`
  - errors: `errno`, `strerror`, `perror`

A program that needs anything else is refused at load time, and every missing
function is named. That list is what to add next.

## What does not work

- Mac apps with windows (no AppKit, Cocoa, or any framework)
- Apple silicon (arm64) programs
- Threads, thread-local variables, C++, Objective-C, Swift
- Programs that make macOS system calls directly
- Most existing tools: `ls`, for example, needs more than this provides
  (option parsing, user names, locales and more)

## Where Windows behaves differently

- A file that is open cannot be deleted or renamed over, and neither can the
  current folder.
- There are no Unix permissions, users or symbolic links. `stat` reports
  `0644` or `0755`, and `lstat` follows links.
- `readdir` reports only files and folders, with a placeholder inode number.
- Time zone names (`%Z`) are empty.

`msw.exe` is not a sandbox. A Mac program run with it can do whatever any
Windows program of yours can do, so only run programs you trust.

Paths are passed to Windows as they are, as UTF-8. Both `/` and `\\` work, but
Mac locations such as `/tmp` or `/usr` do not exist.

## Build and test (on a Mac)

```
brew install llvm lld
./build.sh       # makes build/msw.exe
./test.sh        # needs CrossOver and Rosetta
```

`test.sh` compares each example's output under CrossOver's Wine with its native
macOS output. It has not been run on a real Windows PC yet.
