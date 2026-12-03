#!/bin/bash
# One-time setup: installs the official Polymarket SDK (polymarket-client) in a
# private folder (.venv) next to this file, and creates config.env.
cd "$(dirname "$0")"
echo "Polymarket bot setup"

PY=""
for c in python3.13 python3.12 python3.11 "$HOME/.homebrew/bin/python3" /opt/homebrew/bin/python3 /usr/local/bin/python3 python3; do
  if command -v "$c" >/dev/null 2>&1 && "$c" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)' 2>/dev/null; then
    PY="$c"; break
  fi
done
if [ -z "$PY" ]; then
  echo "Python 3.11 or newer is needed. Install it with:  brew install python@3.12"
  echo "then double-click setup.command again."
  exit 1
fi
echo "Using $("$PY" --version)"

"$PY" -m venv .venv || { echo "Could not create .venv"; exit 1; }
.venv/bin/python -m pip install --quiet --upgrade pip
if ! .venv/bin/python -m pip install "polymarket-client>=0.21,<0.22"; then
  echo "Version 0.21 not found, installing the latest polymarket-client instead."
  .venv/bin/python -m pip install polymarket-client || { echo "Install failed"; exit 1; }
fi
.venv/bin/python -c "import polymarket; print('Polymarket SDK ready, version', getattr(polymarket, '__version__', '?'))"

if [ ! -f config.env ]; then
  cp config.env.example config.env
  echo "Created config.env - open it and fill it in."
fi
chmod 600 config.env
echo "Setup done."
