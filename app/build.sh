#!/bin/sh
# Build app/build/MSW.app. Needs the Xcode command line tools.
set -eu
cd "$(dirname "$0")"
APP=build/MSW.app
rm -rf build
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources/mswlib" build/MSW.iconset

swift icon.swift build/icon.png
for s in 16 32 128 256 512; do
  sips -z $s $s build/icon.png --out build/MSW.iconset/icon_${s}x$s.png >/dev/null
  sips -z $((s * 2)) $((s * 2)) build/icon.png --out "build/MSW.iconset/icon_${s}x$s@2x.png" >/dev/null
done
iconutil -c icns build/MSW.iconset -o "$APP/Contents/Resources/MSW.icns"

swiftc -O -parse-as-library MSWApp.swift Terminal.swift Screen.swift -o "$APP/Contents/MacOS/MSW"
# The app carries its own copy of the msw command.
cp ../msw "$APP/Contents/Resources/msw"
cp ../mswlib/*.py "$APP/Contents/Resources/mswlib/"
cp Info.plist "$APP/Contents/Info.plist"
codesign --force --sign - "$APP"
echo "built $(pwd)/$APP"
