#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"

# PyArrow (a Streamlit dependency) does not yet publish wheels for every
# just-released Python version. Use Python 3.12 for reproducible macOS setup.
PYTHON_BIN=""
if command -v python3.12 >/dev/null 2>&1; then
  PYTHON_BIN="$(command -v python3.12)"
elif command -v brew >/dev/null 2>&1; then
  echo "Python 3.12 was not found. Installing it with Homebrew…"
  brew install python@3.12
  PYTHON_BIN="$(brew --prefix python@3.12)/bin/python3.12"
else
  echo "ERROR: Python 3.12 is required. Install Homebrew, then run: brew install python@3.12" >&2
  exit 1
fi

VENV_DIR=".venv312"
if [[ -x "$VENV_DIR/bin/python" ]]; then
  VENV_VERSION="$("$VENV_DIR/bin/python" -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}")')"
  if [[ "$VENV_VERSION" != "3.12" ]]; then
    echo "Replacing incompatible $VENV_DIR (Python $VENV_VERSION)…"
    rm -rf "$VENV_DIR"
  fi
fi
if [[ ! -x "$VENV_DIR/bin/python" ]]; then
  "$PYTHON_BIN" -m venv "$VENV_DIR"
fi
source "$VENV_DIR/bin/activate"
python -m pip install --upgrade pip
python -m pip install -r requirements.txt

if [[ ! -f .env ]]; then
  cp .env.example .env
  echo "Created .env. WorkMesh AI will show an in-app Snowflake setup form on first launch."
fi

exec python -m streamlit run app.py
