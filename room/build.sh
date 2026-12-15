#!/bin/sh
set -eu
cd "$(dirname "$0")"
out=dist/CoachRoom.app/Contents
mkdir -p "$out/MacOS" "$out/Resources"
node_modules/.bin/tsc --noEmit --strict --allowJs --moduleResolution bundler --module esnext --target es2022 app.ts
node_modules/.bin/esbuild app.ts --bundle --target=es2022 --define:process.env.NODE_ENV='"production"' --outfile="$out/Resources/app.js"
cp index.html ../coach/exercises.json "$out/Resources/"
cp node_modules/vue/LICENSE "$out/Resources/Vue-LICENSE"
version=$(cat ../VERSION)
echo "<plist version=\"1.0\"><dict><key>CFBundleIdentifier</key><string>org.learningcoach.room</string><key>CFBundleExecutable</key><string>CoachRoom</string><key>CFBundleDisplayName</key><string>练习室</string><key>CFBundlePackageType</key><string>APPL</string><key>CFBundleShortVersionString</key><string>${version%%-*}</string><key>NSHighResolutionCapable</key><true/></dict></plist>" >"$out/Info.plist"
swiftc ${SWIFT_FLAGS:-} Store.swift main.swift Smoke.swift -o "$out/MacOS/CoachRoom"
codesign --force --sign - dist/CoachRoom.app
