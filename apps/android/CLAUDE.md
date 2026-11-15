# apps/android — Kotlin + Jetpack Compose app (Phase 3)

Skeleton only; not built in CI. MVVM, Coroutines/Flow, CameraX/Media3. Open the folder in
Android Studio to create the Gradle wrapper, then commit `gradlew`, `gradlew.bat` and
`gradle/wrapper/`. Dependency versions live in `gradle/libs.versions.toml`.

## What the app is responsible for

- Import/capture, low-res proxies, cheap blur/exposure scores, optional MobileCLIP embeddings —
  all on device.
- Strip EXIF/GPS and device metadata before ANY upload.
- Upload only the selected source intervals (with small handles) in original quality, through
  short-lived signed URLs from `services/api`.
- Preview (low-res render) and the guided editor. Editor actions are the shared JSON
  operations (root CLAUDE.md §5.3); the server validates every one.

## Rules

- It is a guided helper, not a timeline NLE.
- No secrets in the binary. Play Integrity / App Check on API calls.
- Kotlin types for the project schema will come from `make schema` (not wired yet); do not
  hand-write a parallel model of the project.
- Module B camera frames never leave the phone (§12).
