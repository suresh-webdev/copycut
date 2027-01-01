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
    ffmpeg -nostdin -v error -y -i "$src" -an -vf 'scale=480:480:force_original_aspect_ratio=decrease:force_divisible_by=2,fps=24' -pix_fmt yuv420p -c:v libx264 -preset veryfast -crf 25 -movflags +faststart "$out/$id.mp4"
    ffmpeg -nostdin -v error -y -ss 1.5 -i "$out/$id.mp4" -frames:v 1 -q:v 3 "$out/$id.jpg"
done
