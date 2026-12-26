#!/bin/sh
# Build, then compare each example's output under Windows (CrossOver's Wine)
# with its native macOS output. Needs Rosetta.
set -eu
cd "$(dirname "$0")"
./build.sh >/dev/null 2>build/build.log || { cat build/build.log; exit 1; }
CX=/Applications/CrossOver.app/Contents/SharedSupport/CrossOver/bin
export CX_BOTTLE_PATH="$PWD/build/bottles"
mkdir -p "$CX_BOTTLE_PATH" build/examples build/run
rm -rf build/run/msw-tmp
export TZ=UTC0
[ -d "$CX_BOTTLE_PATH/msw" ] ||
  "$CX/cxbottle" --bottle msw --create --template win10_64 >/dev/null
for p in hello features files times; do
  for v in "" -old; do
    min=12.0; [ -n "$v" ] && min=10.13
    clang -arch x86_64 -O1 -mmacosx-version-min=$min examples/$p.c -o build/examples/$p$v
    want=0; (cd build/run && ../examples/$p$v 3 "two words") >build/native.out 2>build/native.err || want=$?
    got=0; (cd build/run && "$CX/wine" --bottle msw "$PWD/../msw.exe" ../examples/$p$v 3 "two words") \
      >build/wine.out 2>build/wine.err || got=$?
    if [ $want = $got ] && cmp -s build/native.out build/wine.out &&
       cmp -s build/native.err build/wine.err; then
      echo "ok   $p$v"
    else
      echo "FAIL $p$v (exit $got, expected $want)"
      diff build/native.out build/wine.out; diff build/native.err build/wine.err; exit 1
    fi
  done
done
