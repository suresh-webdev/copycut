# apps/android — Kotlin + Jetpack Compose app (Phase 3)

MVVM, Coroutines/Flow, Compose, Media3. Not built in CI yet. Dependency versions live in
`gradle/libs.versions.toml`.

## Status

The **guided editor** works against a local server on a sample project, previews and exports in the
template's own (fixed) ratio, and saves the authenticated download into Movies. Sign-in, "My videos" and "Templates" (ADR 0005) are built: pick a template and the server fills it
from your videos' profiles. Export of a matched project cuts one piece per used clip on the phone and renders it
server-side, keeping nothing. Not built yet: low-res previews of a matched project (they need the
same pieces; the editor shows its structure). Not yet run end to end on a device.

## Files

| Path | Role |
|---|---|
| `app/src/main/java/app/copycut/MainActivity.kt` | Single activity. `AppRoot`: sign-in first, then three tabs (My videos, Templates, Editor); making a Reel opens it in the editor; the editor's "Account" button opens sign out / delete account (`DELETE /v1/me`). Without Firebase settings (fresh checkout, debug) it skips sign-in and uses the dev token. |
| `.../auth/Auth.kt` | Firebase Authentication (ADR 0005): email + password (Firebase sends verification and reset emails; unverified accounts wait on a "check your inbox" step), Google sign-in via Credential Manager, App Check with Play Integrity in release builds (debug builds skip it: Play Integrity needs a Play-installed app; the local dev API runs with App Check off). Initialised from `BuildConfig` fields filled from the git-ignored `local.properties` (`firebase.projectId`, `firebase.appId`, `firebase.apiKey`, `firebase.webClientId`). `credentials` = fresh ID token + App Check token per call. |
| `.../auth/SignInScreen.kt` | Sign in, create account, forgot password, verify email, continue with Google; plain-language errors (`signInMessage`). |
| `.../data/Credentials.kt` | What identifies the user on each call: Firebase (`Auth.credentials`) or `DevCredentials`. `ApiClient` fetches headers per request; a failed token becomes "Please sign in again." The editor keeps fresh headers (`mediaHeaders`) for the player and the download. |
| `.../media/LibraryScreen.kt` + `LibraryViewModel.kt` | **My videos** (ADR 0005): pick with the system photo picker (persisted read access, no copy), each video analysed ONCE in the background: proxy → `POST /v1/analysis` → upload → poll → download the profile zip → unpack → `DELETE` the job (always, even on failure; else the server's 1-hour cap). One analysis loop at a time; an interrupted one restarts. Manual delete (entry, profile, read access; the video stays in the gallery); entries unused for 60 days are removed on start; "delete my account" removes all of it. |
| `.../media/Library.kt` | `library.json` + `profiles/<key>/` in the app's private storage. `expired` (60-day rule), atomic save, `unpack` accepts only `<64-hex key>/<plain name>` entries (no zip slip). Pure parts unit tested. |
| `.../media/Proxy.kt` | `makeProxy`: Media3 Transformer → H.264, short side 540 px (`proxySize`), same frame rate (cuts need every frame), no audio, NO metadata: a muxer wrapper drops every metadata entry (Media3 otherwise copies the GPS location). |
| `.../templates/TemplatesScreen.kt` + `TemplatesViewModel.kt` | **Templates** (ADR 0005): list (`GET /v1/templates`), "Make my Reel" → bundle of the Ready videos' facts + profiles → `POST /v1/match` → upload → poll until `done` → the editor opens the new project (`EditorViewModel.open`). The bundle is deleted on the phone at once and the job on the server whatever happens; used videos restart their 60-day clock (`LibraryViewModel.markUsed`). |
| `.../media/Bundle.kt` | `buildBundle`: `manifest.json` (each clip's key, duration, upright size, fps, HDR) + `<key>/` profile folders, the names the server's `match_job` accepts; `clipFacts` reads them on the phone (MediaMetadataRetriever). Unit tested. |
| `.../media/Pieces.kt` + `PiecesExport.kt` | **Export from your own videos** (ADR 0005): `piecesFor` (pure, unit tested) = per used clip ONE continuous range covering every moment it is used + 500 ms handles, clamped (continuity: never stitched; cut-out assets come from their parent). `exportWithPieces`: `cutPiece` (Proxy.kt: Media3 trim optimisation = original quality, audio kept, no metadata) → stored zip + manifest → `POST /v1/projects/{id}/render` → upload → poll → download → save to Movies/CopyCut (MediaStore) → `DELETE` the job and the local pieces whatever happens. The editor uses it when every used clip is in the library (`OwnVideos`); the sample project keeps the old export. |
| `.../data/ApiClient.kt` | Calls `server/api` with `HttpURLConnection` + `org.json` (no networking library). Server errors become readable messages. |
| `.../data/ProjectView.kt` | `parseProject`: the few fields the editor shows (texts, clips, footage). `Ops`: builders for the shared editor operations. `zoomCrop`: reframe maths. `canSlide`: Timing stays inside the footage. `snapToFrame`: whole-frame times (frame-exact cuts); `snapToStep`: 100 ms fade steps on whole frames. `maxTextSize`: largest text size that stays inside the frame (UI guard; the server has no such limit). Pure, unit tested. |
| `.../editor/EditorViewModel.kt` | `EditorUiState` as a `StateFlow`; sends operations/undo and polls preview/export jobs. The server's reply is always the new truth. |
| `.../editor/EditorScreen.kt` | Layout: top bar (status, Export, Undo), preview, timeline (text chips + clip strip), tool bar. Done sits beside the selection title, outside the scrolling tools, so it is always visible. |
| `.../editor/ToolSheets.kt` | One bottom sheet per tool: edit text, text style, replace, timing, reframe, transition, beat, swap, colour, remove; with nothing selected: colour look (all clips), section, add clip. Sliders opt out of the system back gesture (edge-to-edge thumbs). |
| `.../editor/PreviewPlayer.kt` | Media3 player for the server-rendered preview (fetched with the user's credentials). Controls appear on a tap and auto-hide, never parked over the picture. |
| `.../render/RenderPlan.kt` | Phone renderer, ADR 0006 stage 1. `planFor`: project JSON → tracks of clips in whole frames (`msToFrame`, the web renderer's rule), cover-fit window (`coverWindow` = `placeCropped`), masks; text, cut-outs, block tracks and animated boxes are listed in `notDrawn`, never dropped silently. Pure, unit tested. |
| `.../render/Colour.kt` | A clip's `color_correct` + auto look as one per-pixel function, sampled into a 65-point table (`FrameRenderer`'s 3D texture) (within 1.25/255 of the Python reference, unit tested). |
| `.../render/ClipDecoder.kt` + `FrameRenderer.kt` | Our own frame loop (replaced Media3's timeline, which showed a wrong frame or two at clip changes). For each Reel frame f, every clip on screen shows exactly source frame `inFrame + (f - startFrame)`: `ClipDecoder` decodes forward (MediaExtractor + MediaCodec → SurfaceTexture) and keeps the last frame that `isDue` (nearest frame). `FrameRenderer` draws the clips in paint order on the background in one GLES 3 shader (cover-fit window, mask by discard, colour as a 65-point 3D texture), encodes H.264 (High where offered; the emulator only offers Baseline) at 20 Mbit/s, BT.709, with presentation time `frameUs(f)`, and copies the music's AAC samples (no re-encode) into Media3's `Mp4Muxer` (moov first, no metadata). Measured 2026-11-19 on the emulator: frame-code test every offset 0, 654/654 frames; trip Reel SSIM vs Remotion mean 0.991, min 0.975 (U/V ≥ 0.993: the loss is Y detail, scaling or the Baseline encoder), 56 s. |
| `app/src/debug/` | Debug-only: plain HTTP allowed to `10.0.2.2` (the emulator's name for the host); `debug/RenderActivity` renders (with `FrameRenderer`) `render/project.json` + media from the app's external files folder into `render/out.mp4` (`adb shell am start -n app.copycut/.debug.RenderActivity`; let the app create the folder before `adb push`, or it can't read the files). |
| `app/src/test/` | JVM unit tests for parsing, operation shapes, reframe maths, error messages. |

## Run it

```
make recreate && make editor            # repo root: sample project + local API on :8000
cd apps/android
JAVA_HOME="/Applications/Android Studio.app/Contents/jbr/Contents/Home" ./gradlew :app:installDebug
./gradlew :app:testDebugUnitTest        # unit tests
```
Port 8000 busy? Run the `make editor` uvicorn command on another port and change `API_BASE` in
`app/build.gradle.kts` locally (don't commit it). On an emulator, drag sliders with
`adb shell input swipe x y x y 150`: an instant `input tap` doesn't move a Compose slider.
All 12 tool sheets were tapped through on the emulator (apply + undo) on 2026-11-17.
Screenshots are not committed: they show frames of the reference Reel (creator content).

Or open `apps/android` in Android Studio and press Run with an emulator. `local.properties`
(`sdk.dir=...`) is git-ignored; Android Studio writes it.

## Rules

- It is a guided helper, not a timeline NLE: a small set of tools, each one bottom sheet that
  builds ONE operation. New tools must map to an operation in `copycut_schema.operations`.
- The app never edits the project JSON itself. It sends operations (root CLAUDE.md §5.3) and
  displays the validated project the server returns.
- Do not hand-write a full model of the project schema; `ProjectView` holds display fields
  only (including each clip's server-computed warnings, shown when the clip is selected). Kotlin schema types will come from `make schema` (not wired yet).
- Debug builds without Firebase settings talk to the local API with a dev token. With them (and
  always in release) every call carries a Firebase ID token and an App Check token. No secrets in
  the repo: Firebase settings live in `local.properties` (the API key in it identifies the app; it
  is restricted in the Firebase console, it is not a secret credential).
- Uploads: only analysis proxies (no audio, no metadata) and, later, the selected intervals;
  through short-lived signed URLs in production. Originals and profiles stay on the phone.
