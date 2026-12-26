#!/bin/sh
# Build build/msw.exe with LLVM (brew install llvm lld). No Windows SDK needed.
set -eu
cd "$(dirname "$0")"
LLVM="$(brew --prefix llvm)/bin"
LLD="$(command -v lld-link)"
mkdir -p build

# Import libraries, generated from the one-line declarations in src/win.h,
# which has a kernel32.dll section followed by an msvcrt.dll section.
exports() { sed -nE 's/^[A-Za-z].*[ *]([A-Za-z_][A-Za-z0-9_]*)\(.*\);$/\1/p'; }
{ echo "LIBRARY kernel32.dll"; echo EXPORTS
  sed -n '/kernel32.dll/,/msvcrt.dll/p' src/win.h | exports; } > build/kernel32.def
{ echo "LIBRARY msvcrt.dll"; echo EXPORTS
  sed -n '/msvcrt.dll \*/,$p' src/win.h | exports; } > build/msvcrt.def
for lib in kernel32 msvcrt; do
  "$LLVM/llvm-dlltool" -m i386:x86-64 -d build/$lib.def -l build/$lib.lib
done

for src in loader.c libsystem.c files.c time.c thunks.s; do
  "$LLVM/clang" --target=x86_64-pc-windows-msvc -O2 -ffreestanding \
    -fno-stack-protector -mno-stack-arg-probe -Wall -c "src/$src" \
    -o "build/${src%.*}.obj"
done
"$LLD" /nologo /entry:start /subsystem:console /stack:8388608 /nodefaultlib \
  /out:build/msw.exe build/loader.obj build/libsystem.obj build/files.obj \
  build/time.obj build/thunks.obj \
  build/kernel32.lib build/msvcrt.lib
echo "built $(pwd)/build/msw.exe"
