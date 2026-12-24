#!/usr/bin/env bash
# Comment on the merged pull request and a line in the branch speed-history-try, for the merge commit $1.
set -euo pipefail
repo=${GITHUB_REPOSITORY:?}
commit=$1
work=$(mktemp -d)

# The merge queue tests the very commit that becomes master.
run=$(gh api "repos/$repo/actions/workflows/tests.yml/runs?event=workflow_dispatch&head_sha=$commit" --jq '.workflow_runs[0].id // empty')
pull=$(gh api "repos/$repo/commits/$commit/pulls" --jq '.[0].number // empty')
if [[ -z "$run" || -z "$pull" ]] || ! gh run download "$run" --repo "$repo" --name speed --dir "$work"; then
  echo "::error::No speed was measured for $commit (run: ${run:-none}, pull request: ${pull:-none})."
  exit 1
fi

git fetch --quiet origin speed-history-try
git worktree add --quiet --detach "$work/history" FETCH_HEAD
python3 tools/speed_note.py "$work/speed.json" --pull "$pull" --commit "$commit" --date "$(git show -s --format=%cs "$commit")" \
  --history "$work/history" --comment "$work/comment.md"

cd "$work/history"
git add history.csv README.md
if ! git diff --cached --quiet; then
  git -c user.name="github-actions[bot]" -c user.email="41898282+github-actions[bot]@users.noreply.github.com" commit --quiet -m "Speed of #$pull"
  git push --quiet origin HEAD:speed-history-try
fi
printf '\n[Run](https://github.com/%s/actions/runs/%s)\n' "$repo" "$run" >> "$work/comment.md"
gh api "repos/$repo/issues/$pull/comments" -F body=@"$work/comment.md" --jq .html_url
