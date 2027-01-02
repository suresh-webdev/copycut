<h1 align="center">CopyCut</h1>

<h3 align="center">Turn your camera roll into an editable reel on Android</h3>

<p align="center">
  <a href="#quick-start">Quick start</a> ·
  <a href="#inside-copycut">Engineering tour</a> ·
  <a href="apps/android/README.md">Android guide</a> ·
  <a href="#licensing">Licensing</a>
</p>

<p align="center">
  <a href="apps/android/README.md"><img alt="Android 8.0 and up" src="https://img.shields.io/badge/Android-8.0%2B-3DDC84?logo=android&amp;logoColor=white"></a>
  <img alt="Kotlin and Jetpack Compose" src="https://img.shields.io/badge/Kotlin-Jetpack%20Compose-7F52FF?logo=kotlin&amp;logoColor=white">
  <img alt="30 templates" src="https://img.shields.io/badge/Templates-30-E94691">
  <a href="#licensing"><img alt="All rights reserved" src="https://img.shields.io/badge/License-All%20rights%20reserved-8754BC"></a>
</p>

<p align="center">
  Pick a style, add your videos and photos, and let CopyCut arrange the shots.
  Change a title, swap a clip or adjust the timing before exporting an MP4.
  The Android editor works on your phone without a sign-in or an editing server.
</p>

<p align="center">Created by <a href="https://github.com/suresh-webdev"><strong>Suresh</strong> (@suresh-webdev)</a></p>

---

## What CopyCut does

- **Start with a style.** Choose a portrait or landscape edit. Each template describes shot timing, framing, text and layers. Watch the reference reel when its preview is available.
- **Find footage.** Select media yourself or ask CopyCut to suggest up to eight videos. An optional local index lets you reuse earlier analysis across styles.
- **Match shots.** With the optional vision model, CopyCut compares moments in your clips with each shot in the template. You can also make a reel using timing alone.
- **Edit the result.** Replace and reframe shots, edit text, change music, adjust the colour look or undo changes.
- **Choose an export size.** Compare dimensions and estimated file sizes before saving an H.264 MP4. Resolution choices depend on the device encoder.

### One trip, three different edits

The same footage can fill a grid of simultaneous shots, a sequence of wide city views or a fast set of match cuts. A slot is a place for footage in a composition. Several slots can be visible at once, and one video can supply multiple slots.

| Style | Canvas | Duration | Slots |
| --- | --- | ---: | ---: |
| [Collage Montage](templates/travel_v10.json) | 1080 × 1920 | 10.6 s | 26 |
| [Handwritten City Montage](templates/travel_v11.json) | 1920 × 1080 | 20.3 s | 22 |
| [Sideways Action Match Cuts](templates/travel_v12.json) | 1080 × 1920 | 17.6 s | 16 |

## Quick start

These build instructions are for authorised developers. See the [licence](LICENSE) before using the code.

Use **JDK 17**, **Android SDK Platform 35** and an **ARM64** Android 8.0+ phone or emulator. Set `ANDROID_HOME` or open `apps/android` in Android Studio to configure the SDK.

```sh
git clone https://github.com/suresh-webdev/copycut.git
cd copycut/apps/android
./gradlew assembleDebug testDebugUnitTest
./gradlew installDebug
```

The APK is at `app/build/outputs/apk/debug/app-debug.apk` relative to the Android directory. The install step needs a connected device. On Windows use `gradlew.bat`.

**Make your first reel.** Tap **Create a Reel** → **Collage Montage** → **Add**. Pick a few short videos, tap **Make without AI · Choose resolution**, then export. Reopen the project under **Your Reels** to change a shot or title.

> The public checkout includes template definitions and reference vectors. Original preview videos, soundtracks and model weights are separate. Without those assets, you can still select a style, edit your own footage and export. See the [Android guide](apps/android/README.md) for local asset paths and the [Wi-Fi test guide](apps/android/WIFI_TEST.md) for private test builds.

## Inside CopyCut

A template and an editable project share [one JSON schema](packages/schema/project.schema.json). A template starts with empty slots. Matching assigns media and time ranges to them. The editor changes those assignments and layer settings, so replacing one shot doesn't require rebuilding the whole reel.

```mermaid
flowchart LR
    A[Videos and photos] --> B[Local analysis]
    B --> C[Shot selection]
    T[Template] --> C
    C --> D[Editable project]
    D --> E[OpenGL compositor]
    E --> F[H.264 MP4]
```

### Engineering tour

| Question | Implementation |
| --- | --- |
| How many clips can a phone analyse at once? | [Worker scheduling](apps/android/app/src/main/java/app/copycut/analysis/AnalysisWorkers.kt) balances CPU cores, memory headroom and decoder limits. [Tests](apps/android/app/src/test/java/app/copycut/analysis/AnalysisWorkersTest.kt) cover low-memory behaviour. |
| How does the matcher avoid repeating footage? | [Shot selection](apps/android/app/src/main/java/app/copycut/templates/LookFill.kt) scores time windows and penalises overlap with earlier choices. |
| How do edits stay reversible? | [Editor operations](apps/android/app/src/main/java/app/copycut/editor/Operations.kt) update the project. [PhoneReels](apps/android/app/src/main/java/app/copycut/editor/PhoneReels.kt) manages local projects and previews. |
| How does a project become a video? | [FrameRenderer](apps/android/app/src/main/java/app/copycut/render/FrameRenderer.kt) composes frames with OpenGL ES and sends them to Android's MediaCodec encoder. |
| How does the small installer work? | [Asset transfer](apps/android/app/src/main/java/app/copycut/delivery/AssetTransfer.kt) resumes downloads and verifies their hashes. |

### Development tools

The Android build stands alone. For the Python and TypeScript tooling, use Python 3.12, Node.js 20+, FFmpeg, ffprobe and Make. Run these commands from the repository root.

```sh
make setup       # Install Python and renderer dependencies
make check       # Run lint, type checks and tests
make still       # Render a sample layout to build/himachal-300.png
make api         # Start the local development API on port 8000
```

Run `make help` for other tasks. Some commands require local media or model files. The development API uses test authentication and should stay on localhost.

| Directory | Purpose |
| --- | --- |
| [apps/android](apps/android/) | Kotlin and Compose editor, local media index, inference and export |
| [packages](packages/) | Project schema, validators and media handling |
| [engine](engine/) | Desktop matching, Remotion rendering and timeline export |
| [server/api](server/api/) | FastAPI service and local browser editor |
| [templates](templates/) | Template definitions, reference vectors and authoring tools |
| [studio](studio/) | Reference analysis and evaluation |
| [docs/adr](docs/adr/) | Architecture decisions and trade-offs |

## Licensing

**Copyright © 2026–2027 Suresh (@suresh-webdev). All rights reserved.**

This repository is published for educational inspection and professional portfolio review. No permission is granted to commercially exploit, modify, redistribute or incorporate this software into other products without prior written permission, except where independently permitted by applicable law or GitHub's terms.

See the [full notice](LICENSE). For permission requests, contact [Suresh](https://github.com/suresh-webdev).

Third-party software, fonts, model weights and media retain their respective terms.
See the [font notices](engine/renderer/src/fonts/) and [Remotion licence](https://www.remotion.dev/docs/license).
