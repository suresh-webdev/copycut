# services/assistant — the only place that talks to an LLM/VLM

Two jobs (root CLAUDE.md §5.1 step 8, §5.4):
1. Edit explanation: a shot-by-shot description written from the measured JSON only, never
   from raw pixels.
2. Text commands: function calling turns a user instruction into the shared editor operations
   (`swap_source`, `slide_interval`, `snap_to_beat`, `edit_text`, …). It never writes project
   JSON directly; operations are validated server-side, previewed and undoable. Ambiguous →
   ask the user.

## Status

Config only: `src/aurashot_assistant/config.py` loads `config.toml` (`provider`, `model`,
`timeout_s`, `max_retries`, `max_frames_per_request`) and rejects more than 8 frames per
request.

## Rules

- Free, open-source, self-hosted models only: no paid or hosted model APIs. LLM/VLM client
  libraries may be imported here and nowhere else in the repo.
- Send the minimum: never whole user videos, at most the configured number of frames.
- The model name lives in `config.toml`. Before changing it, check that the licence of the
  model's weights allows commercial use.
- No API keys are needed for self-hosted models; any credential still comes from Secret
  Manager, never the repo or the config file.
- Every call has a timeout and retries. Nothing from prompts or responses goes into logs.
- Eval: commands must produce valid operations on the eval set before this is called working.
