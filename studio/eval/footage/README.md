# Footage matching benchmark

Use the same source clips, template, and soundtrack for the baseline and revised Reel. Generate
reference vectors with `make embeddings`, then run the matcher and render both projects. The
phone's match worker reads published reference vectors and soundtrack sidecars with the same
stem as its template. Pass the original soundtrack with `--soundtrack` to compare music fit.
Keep all media, profiles, votes, and answers in an ignored build directory.

```sh
.venv/bin/python -m copycut_eval.footage \
  --project "$NEW/project.json" --media "$NEW/public" --render "$NEW/reel.mp4" \
  --baseline "$OLD/project.json" --baseline-media "$OLD/public" \
  --baseline-render "$OLD/reel.mp4" \
  --profiles build/profiles --refs build/embeddings/himachal_v1.npz \
  --soundtrack "$SONG" \
  --blind-dir build/footage-eval/pairs --out build/footage-eval/metrics.json
```

- **Shake** is the RMS of high-frequency camera movement in percent of frame width per second.
  The report includes static shots before correction and the remaining movement predicted from
  the crop tracks. `renderedShake` measures the MP4 separately. A null per-slot result means the
  rendered layer had fewer than three samples or its shared visible rectangle was too small.
- **Relation error** is the mean absolute difference between the reference cut's cosine and the
  selected footage's cosine. The evaluator pairs outgoing and incoming regions at the cut,
  preferring the same screen area when multiple regions change at once.
- **Scene changes** count adjacent flashes whose picks come from different footage clusters.
- **Music fit** compares on-screen activity with local soundtrack intensity, action peaks with
  detected accents, and changes in movement across cuts away from musical accents.
- **Blind flow preference** samples 30 cut times. In each paired clip, A is on the left and B on
  the right. Choose which edit flows better between the shots, fill in `ballot.json`, and pass it
  as `--ballot`. Leave `answer.json` unopened while rating. The acceptance target is at least 21
  of 30 votes for the revised edit.
- **Top-3 hit rate** takes `--human-picks` with a JSON object keyed by slot ID. Each value is a
  list of acceptable `{ "assetId": "clip_01", "inMs": 1200, "outMs": 1800 }` intervals.
  A shortlisted clip counts if it is the same asset and its interval has at least 0.5
  intersection-over-union with a human pick. Run on three to five footage sets before setting a
  quality target.

For a quick contact sheet, run `ffmpeg -i reel.mp4 -vf 'fps=1,scale=135:240,tile=8x3' -frames:v 1 sheet.jpg`.

The picture-interest prompts live in `engine/footage/src/copycut_footage/match_config.toml`.
Run this command after changing them to regenerate the shipped vectors from the pinned local
SigLIP weights.

```sh
.venv/bin/python - <<'PY'
from pathlib import Path
from copycut_footage.content import write_interest_vectors

folder = Path('engine/footage/src/copycut_footage')
write_interest_vectors(folder / 'match_config.toml', folder / 'interest_prompts.npz')
PY
```
