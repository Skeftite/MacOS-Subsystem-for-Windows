#!/bin/sh
# Build app/build/MSW.app. Needs the Xcode command line tools.
set -eu
cd "$(dirname "$0")"
APP=build/MSW.app
rm -rf build
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources/mswlib"

# Compiled from MSW.icon by icon.sh.
cp icon/Assets.car icon/MSW.icns "$APP/Contents/Resources/"
# Drawn by fileicons/draw.swift.
cp fileicons/*.icns "$APP/Contents/Resources/"
# macOS picks the language; English if it is none of these.
cp -R en.lproj vi.lproj "$APP/Contents/Resources/"

swiftc -O -parse-as-library MSWApp.swift Running.swift Explorer.swift WindowsFiles.swift Terminal.swift Screen.swift WindowsIcon.swift -o "$APP/Contents/MacOS/MSW"
# The app carries its own copy of the msw command.
cp ../msw "$APP/Contents/Resources/msw"
cp ../mswlib/*.py ../mswlib/*.m "$APP/Contents/Resources/mswlib/"
cp Info.plist "$APP/Contents/Info.plist"
codesign --force --sign - "$APP"
echo "built $(pwd)/$APP"
