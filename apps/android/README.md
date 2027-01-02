# CopyCut for Android

The default build edits and exports on the device. You can run it without a
server, Firebase settings, Python or Node.js.

## Build and install

Use JDK 17, Android SDK Platform 35 and an ARM64 device or ARM64 emulator
running Android 8.0 (API 26) or later. Set `ANDROID_HOME` to the SDK directory
or let Android Studio create `local.properties` when you open this folder.

From `apps/android/` on macOS or Linux, run the following commands. On Windows,
use `gradlew.bat` in place of `./gradlew`.

```sh
./gradlew assembleDebug testDebugUnitTest
./gradlew installDebug
```

The first command builds `app/build/outputs/apk/debug/app-debug.apk` and runs
the JVM tests. The second installs it on a connected device. Use the repository
checkout for tests because some check the Android implementation against
fixtures and configuration files outside the app directory.

## Try the base build

1. Put a few short videos on the device. Tap **Create a Reel**.
2. Choose **Collage Montage** and add clips with **Add**. A style with no
   preview video opens the media picker screen directly.
3. Choose **Make without AI · Choose resolution**. Try 720p if available.
4. Open the saved reel, change a title or replace a shot, then use **Save**
   to export another version.

## Auto Edit

1. Choose **Create a Reel → Auto Edit · No template**. Add up to 15 items
   manually or let CopyCut suggest up to eight videos and photos. The gallery
   scan checks exposure, detail and colour variety on a small preview of each
   item. The index path first shortlists up to 48 visually varied items.
2. Review the picks and tap **Next · Music & style**. Choose a local audio file
   (WAV, MP3, FLAC, M4A) or a video with sound (including MP4), or leave the
   edit silent. Format support depends on device decoders. CopyCut keeps AAC
   where possible and requests 256 kbps AAC for conversion.
   Choose the start and length, loop the preview and tap **Use section**.
   CopyCut analyses just this excerpt (up to 30 seconds) for energy peaks. Without clear
   accents it uses the planned timing.
3. **Simple** uses clean cuts and is unlimited. **Cinematic** uses shot lengths
   from the local template library, a colour grade, photo motion and fades.
   Both styles are unlimited during quality testing. Billing is disabled.
4. Select a resolution and export. The estimate uses the target duration.
   Reopen the saved project to adjust individual shots.

A third, optional [Mac AI Director](DIRECTOR.md) mode sends selected preview
frames to your Mac for Lighthouse and Qwen inference.

Both on-phone modes sample up to nine frames per video and favour clear stretches.
The output is vertical and targets the chosen length, or 15 seconds without music. Short footage can produce a shorter edit. This version uses local
rules and template statistics. It does not send footage for model training.

## Optional local assets

Paths below are relative to the repository root. Only use assets you have
permission to use and distribute.

| Local path | What it enables |
| --- | --- |
| `build/phone-models/looks.onnx` | Visual matching with SigLIP 2 |
| `build/phone-models/cutouts/{enc,first,track}.onnx` | Subject cut-outs |
| `build/template-previews/` | Reference videos and posters in debug builds |
| `build/template-audio/` | Template soundtracks |

The [build script](app/build.gradle.kts) picks up local assets when present.
For a smaller private test build, see the [Mac Wi-Fi installer guide](WIFI_TEST.md).
That build requires a matching local catalog and certificate. The default build
has no dependency on the test server.

## Where to look

- [App navigation](app/src/main/java/app/copycut/MainActivity.kt)
- [Gallery and saved reels](app/src/main/java/app/copycut/media/)
- [Analysis and inference](app/src/main/java/app/copycut/analysis/)
- [Template matching](app/src/main/java/app/copycut/templates/)
- [Editor operations](app/src/main/java/app/copycut/editor/)
- [Rendering and encoding](app/src/main/java/app/copycut/render/)
- [JVM tests](app/src/test/java/app/copycut/) and [device test plan](REEL_TEST_PLAN.md)
