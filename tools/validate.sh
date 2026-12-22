#!/usr/bin/env bash
# Validate Cupid.js: plugin and marketplace manifests, self-tests, and the public release build.
set -euo pipefail
cd "$(dirname "$0")/.."
if command -v ruff >/dev/null 2>&1; then
  echo "== ruff (real errors only, as in CI)"; ruff check --select E9,F src/lib tools
else
  echo "ruff not found: skipped the linter (CI runs it)"
fi
echo "== self-tests"; python3 tools/selftest.py
if command -v claude >/dev/null 2>&1; then
  echo "== claude plugin validate src --strict"; claude plugin validate src --strict
  echo "== claude plugin validate . (marketplace)"; claude plugin validate .
  echo "== claude plugin validate public/js (what the marketplace serves)"; claude plugin validate public/js
  echo "== release build"; out="$(python3 tools/release.py "$(mktemp -d)/js")"; claude plugin validate "$out"
else
  echo "claude CLI not found: skipped the manifest validator"
fi
