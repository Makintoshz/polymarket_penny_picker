#!/bin/bash
# Starts the bot. LIVE=no in config.env = dry run; LIVE=yes = real orders.
# Keeps the Mac awake while it runs. Ctrl+C or close the window to stop.
cd "$(dirname "$0")"
PY=python3
[ -x .venv/bin/python ] && PY=.venv/bin/python
caffeinate -i "$PY" live_bot.py 2>&1 | tee -a live_bot.log
