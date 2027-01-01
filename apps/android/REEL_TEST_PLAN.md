# Android reel workflow

## Delivery

Ship one signed debug APK that updates the earlier test build in place. Keep all
models, style music, posters and full reference videos available offline. Before
sharing, verify the signing certificate, model count and every preview against
the corresponding original. Keep reference media local to the test build.

## Checks in order

1. Build from local reference files. Open a portrait and a landscape style.
   Check audio, orientation, seeking, looping and pause on leaving the app.
2. Try denied, partial and full gallery permissions. Include more than 12
   eligible videos. Check that an older clip can win, already selected items
   are excluded and an edited clip invalidates its cached sample.
3. Check low-memory and multicore scheduling. Retry failed parallel reads
   serially. Confirm one unreadable input does not discard good matches.
4. Make a quick draft, then a full reel. Check progress on the creation and
   home screens. Compare estimates with elapsed time. Confirm 100% appears
   only after saving. Check the low-match override and the original soundtrack.
5. Exercise normal and compatibility export with known frame counts. Verify
   dimensions, duration, playable video and sound. On a failure, record the
   stage and diagnostic without exposing filenames. Check that interrupted
   saves do not leave pending gallery entries.
6. Run unit tests, install the final single APK on a test device and repeat
   the original eight-clip case on the affected phone when available.

## Gallery index and resolution checks

1. On Home, create a local index with selected photos and videos. Repeat with
   full gallery access. Include a recognizable editor export and verify it is
   excluded from the automatic gallery query. Check that the index survives
   an app restart and that Refresh detects changes. Clear only the index.
2. Open two styles in succession. Each starts empty. Add items manually or
   use Match from index. Remove an item without invalidating saved reels.
3. Make a reel without AI at 720p or 1080p. Check photo orientation, sound,
   aspect ratio and actual dimensions. Reopen the editor, choose Export, and
   verify another resolution and the saved file size. Estimated MB depends
   on bitrate and duration. Upscaling cannot restore missing source detail.
