#!/usr/bin/env bash
# Writes coverage.json, measured for the commit $1, into the branch coverage. $2: the result of the tests.
set -euo pipefail
commit=$1
failed=()
if [[ "$2" != success ]]; then failed=(--failed); fi
work=$(mktemp -d)

if git fetch --quiet origin coverage; then
  git worktree add --quiet --detach "$work/history" FETCH_HEAD
else  # the first time
  git worktree add --quiet --orphan -b coverage "$work/history"
fi
python3 tools/coverage_note.py coverage.json --commit "$commit" --date "$(date -u +%F)" --history "$work/history" "${failed[@]}"
cat "$work/history/README.md" >> "${GITHUB_STEP_SUMMARY:-/dev/stdout}"

cd "$work/history"
git add history.csv README.md coverage.svg tests.svg
if ! git diff --cached --quiet; then
  git -c user.name="github-actions[bot]" -c user.email="41898282+github-actions[bot]@users.noreply.github.com" commit --quiet -m "Coverage of ${commit:0:7}"
  git push --quiet origin HEAD:refs/heads/coverage
fi
