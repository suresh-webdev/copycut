# CopyCut private Wi-Fi build

Install only `build/apk/copycut-wifi.apk` on the phone. Keep the phone and Mac
on the same trusted Wi-Fi with the Mac awake. The first launch automatically
loads missing files. Leave the app open until Home reports offline availability.
To restart the four-hour server on this Mac, double-click
`apps/android/tools/Start-CopyCut.command`, then tap Resume download.

The local server binds to the Mac's private en0 address and loopback on port
18746. It only serves known files by their SHA-256 paths. It accepts no
uploads. Anyone on the LAN with the APK can request these assets while the
server runs. Do not port-forward it. The Android client trusts the local
certificate only for this transfer, verifies each file against the signed APK
catalog and keeps the data in private app storage. Clearing app data or
uninstalling removes the downloaded assets.

## Rebuild on the test Mac

From the repository root with the local reference videos, template audio,
models, ffmpeg and Python 3.11+ available:

```sh
bash apps/android/tools/previews.sh
/opt/homebrew/bin/python3 apps/android/tools/wifi_assets.py prepare
cd apps/android
./gradlew -PwifiInstaller=true assembleDebug testDebugUnitTest
cp app/build/wifi-build/outputs/apk/debug/app-debug.apk ../../build/apk/copycut-wifi.apk
```

Keep the generated key in the ignored build directory private. Regenerating
the certificate requires a matching APK rebuild. Rebuild the catalog and
restart the server if any source file changes. The Wi-Fi option is for local
debug testing. The regular build keeps the offline packaging workflow.
Public distribution requires hosted, licensed assets and a production build.
