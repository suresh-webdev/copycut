#!/bin/bash
# Local debug previews from the same reference files used by make template-audio.
set -eu
cd "$(dirname "$0")/../../.."
out=build/template-previews
mkdir -p "$out"
for doc in templates/*.json; do
    id=$(basename "$doc" .json)
    src=templates/videos/${id#travel_}.mp4
    if [ "$id" = himachal_v1 ]; then src=templates/videos/template.mp4; fi
    # Preserve the original audio, video, timing and rotation metadata byte for byte.
    cp "$src" "$out/$id.mp4"
    # Only the grid poster needs to fit a small card.
    ffmpeg -nostdin -v error -y -ss 1.5 -i "$src" -vf 'scale=640:640:force_original_aspect_ratio=decrease' -frames:v 1 -q:v 3 "$out/$id.jpg"
done
