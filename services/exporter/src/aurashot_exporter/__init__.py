"""JSON project → editor package (CLAUDE.md §5.6). Built on OpenTimelineIO (Phase 2).

Package layout (zip):
  timeline.{fcpxml,xml,otio}   real cuts, in/out, tracks, dissolves, beat markers
  overlays/*.mov       ProRes 4444 + alpha for non-transferable graphics (text, strips, effects)
  text.txt             text content for retyping in the target editor
  media/               originals for the selected intervals, relative paths
  project.json + reference.mp4

Modules:
  timecode.py   ms ↔ frame, shared rounding rule          <- implemented
  timeline.py   project → otio.Timeline
  package.py    zip assembly
"""
