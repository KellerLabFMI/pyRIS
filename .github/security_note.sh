#!/usr/bin/env bash
# Writes into the branch coverage whether the security check of the commit $1 ran. $2: the result of the job, which says nothing about findings.
set -euo pipefail
commit=$1
failed=()
if [[ "$2" != success ]]; then failed=(--failed); fi
work=$(mktemp -d)

git fetch --quiet origin coverage
git worktree add --quiet --detach "$work/history" FETCH_HEAD
python3 tools/security_note.py "$work/history" --commit "$commit" --date "$(date -u +%F)" "${failed[@]}"

cd "$work/history"
git add security.svg
if [[ -e security.md ]]; then git add security.md; fi  # not there until a check has finished
if ! git diff --cached --quiet; then
  git -c user.name="github-actions[bot]" -c user.email="41898282+github-actions[bot]@users.noreply.github.com" commit --quiet -m "Security check of ${commit:0:7}"
  git push --quiet origin HEAD:refs/heads/coverage
fi
