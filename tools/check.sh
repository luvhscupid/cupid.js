#!/usr/bin/env bash
# Everything to run before a push: the tests, then Claude Code's own validator if it's here.
set -euo pipefail
cd "$(dirname "$0")/.."
py=python3; "$py" -c '' 2>/dev/null || py=python
"$py" tools/test_cupid.py
if command -v claude >/dev/null 2>&1; then
  claude plugin validate src --strict
  claude plugin validate .
else
  echo "claude isn't installed here: skipped its validator"
fi
