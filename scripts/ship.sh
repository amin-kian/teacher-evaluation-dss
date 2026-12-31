#!/usr/bin/env bash
# Ship one slice: run the whole suite, then commit and push.
#
#   ./scripts/ship.sh "fix(scope): behaviour change"
#
# The script stops at the first failure (test, commit or push) so a red suite
# never reaches `origin`. Its full output is meant to be pasted into the task
# summary: anything it refuses to do has to be named there, never skipped
# silently.
set -euo pipefail

cd "$(dirname "$0")/.."

message="${1:-}"
if [[ -z "$message" ]]; then
  echo "usage: scripts/ship.sh \"<conventional commit message>\"" >&2
  exit 64
fi

echo "==> git status"
git status --short

# Use the repository virtualenv when it exists, so the script also runs from a
# shell where the environment has not been activated yet.
if [[ -x ".venv/bin/python" ]]; then
  echo "==> .venv/bin/python -m pytest -q"
  .venv/bin/python -m pytest -q
else
  echo "==> pytest -q"
  pytest -q
fi

echo "==> git add -A"
git add -A
git status --short

echo "==> git commit"
git commit -m "$message"

echo "==> git push origin HEAD"
git push origin HEAD

echo "==> shipped: $message"
