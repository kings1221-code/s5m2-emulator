#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
app="../../work/S5M2 Rear Controls.app"
executable="$app/Contents/MacOS/RearControls"
if [[ ${1:-} == --if-needed && -x "$executable" &&
      -f "$app/Contents/Info.plist" &&
      -f "$app/Contents/Resources/rear_input.py" &&
      -f "$app/Contents/Resources/observe-camera.py" &&
      ! RearControls.swift -nt "$executable" && ! build.sh -nt "$executable" &&
      ! rear_input.py -nt "$app/Contents/Resources/rear_input.py" &&
      ! ../tools/observe-camera.py -nt "$app/Contents/Resources/observe-camera.py" ]]; then
    exit 0
fi
mkdir -p "$app/Contents/MacOS" "$app/Contents/Resources"
swiftc -parse-as-library RearControls.swift -o "$executable"
cp rear_input.py ../tools/observe-camera.py "$app/Contents/Resources/"
cat > "$app/Contents/Info.plist" <<'PLIST'
<?xml version="1.0" encoding="UTF-8"?>
<plist version="1.0"><dict>
<key>CFBundleIdentifier</key><string>local.s5m2.rearcontrols</string>
<key>CFBundleName</key><string>S5M2 Rear Controls</string>
<key>CFBundleExecutable</key><string>RearControls</string>
<key>CFBundlePackageType</key><string>APPL</string>
<key>NSHighResolutionCapable</key><true/>
</dict></plist>
PLIST
codesign --force --sign - "$app"
