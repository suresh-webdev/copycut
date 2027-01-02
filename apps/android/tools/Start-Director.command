#!/bin/bash
set -eu
cd "$(dirname "$0")/../../.."
export PATH="/opt/homebrew/bin:/usr/local/bin:$PATH"
export OLLAMA_HOST=127.0.0.1:11449
export HF_HUB_OFFLINE=1
export PYTHONPATH="$PWD/build/director/deps:$PWD/build/director/lighthouse-main"
if ! curl -fsS --max-time 2 http://127.0.0.1:11449/api/tags >/dev/null 2>&1; then
    ollama serve >build/director/ollama.log 2>&1 &
    runner=$!
    trap 'kill "$runner" 2>/dev/null || true' EXIT
    sleep 3
fi
.venv/bin/python apps/android/tools/director_server.py
