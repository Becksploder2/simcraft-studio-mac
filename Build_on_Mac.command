#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
if ! command -v xcrun >/dev/null 2>&1; then
  echo "This build script must run on a Mac with Xcode Command Line Tools installed."
  exit 1
fi
APP="Simscraft Studio.app"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"
cp -R Resources/. "$APP/Contents/Resources/"
if python3 -c 'import PyInstaller' >/dev/null 2>&1; then
  (cd Resources/ModManager && python3 -m unittest -v)
  MOD_WORK="$(mktemp -d)"
  trap 'rm -rf "$MOD_WORK"' EXIT
  python3 -m PyInstaller --noconfirm --clean --onedir --name SimcraftModsCenter --distpath "$MOD_WORK/dist" --workpath "$MOD_WORK/work" --specpath "$MOD_WORK" Resources/ModManager/manager.py
  mkdir -p "$APP/Contents/Resources/ModManager/BundledCenter"
  cp -R "$MOD_WORK/dist/SimcraftModsCenter/." "$APP/Contents/Resources/ModManager/BundledCenter/"
fi
cp Info.plist "$APP/Contents/Info.plist"
iconutil -c icns AppIcon.iconset -o "$APP/Contents/Resources/AppIcon.icns"
xcrun swiftc -parse-as-library -framework SwiftUI -framework AppKit -O SimcraftNative.swift -o "$APP/Contents/MacOS/SimscraftStudio"
chmod +x "$APP/Contents/MacOS/SimscraftStudio"
echo "Built $APP. Open it to test before sharing."
