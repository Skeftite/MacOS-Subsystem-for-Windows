#!/bin/sh
# Compile MSW.icon (Liquid Glass, editable in Icon Composer) into icon/.
# Needs full Xcode; the result is kept so build.sh works without it.
set -eu
cd "$(dirname "$0")"
export DEVELOPER_DIR="${DEVELOPER_DIR:-/Applications/Xcode.app/Contents/Developer}"
rm -rf icon
mkdir icon
"$DEVELOPER_DIR/usr/bin/actool" MSW.icon --compile icon --app-icon MSW \
  --platform macosx --minimum-deployment-target 14.0 \
  --output-partial-info-plist /dev/null --errors --warnings
ls icon
