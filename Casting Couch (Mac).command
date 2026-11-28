#!/bin/bash
# The Casting Couch on macOS: double-click in Finder. First run makes a private Python environment (app/.venv)
# and installs PyQt6. Needs Python 3.10+ (python.org or Homebrew) and the Codex CLI
# (npm install -g @openai/codex, then: codex login).
cd "$(dirname "$0")/app" || exit 1
export PATH="/opt/homebrew/bin:/usr/local/bin:$HOME/.npm-global/bin:$PATH"
if [ ! -x .venv/bin/python ]; then
  echo "First run: setting up Python environment..."
  python3 -m venv .venv || { echo "Python 3 not found: install it from python.org or with Homebrew (brew install python)"; read -r; exit 1; }
  .venv/bin/python -m pip install --quiet --upgrade pip
  .venv/bin/python -m pip install --quiet -r requirements.txt || { echo "Installing PyQt6 failed"; read -r; exit 1; }
fi
command -v codex >/dev/null || echo "WARNING: Codex CLI not found. Install Node.js, then: npm install -g @openai/codex && codex login"
exec .venv/bin/python casting_couch.py "$@"
