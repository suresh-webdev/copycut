"""LLM layer (CLAUDE.md §5.1 step 8, §5.4). The only service that talks to a hosted LLM/VLM.

Rules:
  - Explanations are written from measured JSON only, never from raw pixels.
  - Text commands → function calls → validated editor operations (never raw JSON edits).
  - Ambiguity → ask the user.
  - Never send whole user videos; minimum frames only, and only under no-training terms.

Modules (Phase 5):
  config.py   provider/model from config.toml                 <- implemented
  explain.py  shot-by-shot explanation from template JSON
  commands.py text → operations (shared op set with editor + API)
"""
