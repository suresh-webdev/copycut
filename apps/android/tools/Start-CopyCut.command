#!/bin/bash
set -eu
cd "$(dirname "$0")"
exec /opt/homebrew/bin/python3 wifi_assets.py serve
