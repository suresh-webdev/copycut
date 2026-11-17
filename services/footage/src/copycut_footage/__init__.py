"""User footage → continuous segments + features → slot matching (CLAUDE.md §5.2).

Pipeline (to build, Phase 1):
  segment.py   split each video into continuous shots (PySceneDetect / TransNetV2)
  features.py  ~2 fps samples: embedding, blur/exposure/shake, person boxes, pose, motion
  candidates.py  windows within a single shot              <- implemented
  score.py     slot x window scores (similarity, motion, crop fit, quality, color, pose)
  assign.py    global beam search over the whole Reel (not per-slot greedy)
  refine.py    snap action peaks to beats (slide within the same asset only)
"""
