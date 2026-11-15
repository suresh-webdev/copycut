"""Reference Reel → measured analysis → template JSON (CLAUDE.md §5.1, analysis by synthesis).

Stages (to build, Phase 4; the hand-made template comes first, Phase 0):
  ingest.py       probe + limits + 720p CFR proxy + audio          <- implemented
  layout.py       background detection, region rects, keyframe fit
  cuts.py         shot detection inside each box-stabilised region crop
  transitions.py  fit fade/zoom/wipe/cut models at each boundary, lowest residual wins
  text.py         OCR, colour, size, animation, nearest font from curated set
  audio.py        beats / onsets / sections
  signatures.py   per-slot embeddings, shot type, motion, colour, pose
  validate.py     re-render with reference content, compare; unsupported → warnings
"""
