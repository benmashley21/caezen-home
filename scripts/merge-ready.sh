#!/usr/bin/env bash
# Maintainer tool. Merges every open PR you wrote (not other people's, not forks) whose checks have passed, oldest
# first, then brings the local checkout up to date.
# Stops at the first PR whose checks fail (later ones may build on it). Draft PRs are skipped, so mark one a draft
# (gh pr ready N --undo) to hold it back. Run from anywhere: scripts/merge-ready.sh
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."

WAIT_MIN=15   # longest to wait for pending checks on one PR
merged=()
before=$(git rev-parse --abbrev-ref HEAD)
branches=()

drafts=$(gh pr list --state open --author @me --json number,isDraft,isCrossRepository --jq '[.[] | select(.isDraft and (.isCrossRepository | not)) | "#\(.number)"] | join(" ")')
if [ -n "$drafts" ]; then echo "Skipping drafts: $drafts"; fi

while IFS=$'\t' read -r num title branch; do
  [ -n "$num" ] || continue
  if gh pr checks "$num" 2>&1 | grep -qE '\bpending\b|\bqueued\b|\bin_progress\b'; then
    echo "#$num $title: waiting for checks (up to ${WAIT_MIN} min)"
    timeout "$((WAIT_MIN * 60))" gh pr checks "$num" --watch >/dev/null 2>&1 || true
  fi
  rc=0; gh pr checks "$num" >/dev/null 2>&1 || rc=$?
  if [ "$rc" -eq 8 ]; then echo "#$num $title: checks still pending — stopped"; break; fi
  if [ "$rc" -ne 0 ]; then echo "#$num $title: checks failed — stopped"; break; fi
  gh pr merge "$num" --merge --delete-branch >/dev/null
  echo "#$num $title: merged"
  merged+=("#$num")
  branches+=("$branch")
done < <(gh pr list --state open --author @me --json number,title,headRefName,createdAt,isDraft,isCrossRepository \
  --jq 'sort_by(.createdAt) | .[] | select((.isDraft | not) and (.isCrossRepository | not)) | [.number, .title, .headRefName] | @tsv')

if [ "${#merged[@]}" -eq 0 ]; then
  echo "Nothing to merge"
  exit 0
fi

on_merged=0
for b in "${branches[@]}"; do [ "$b" = "$before" ] && on_merged=1; done
if [ "$before" = "main" ] || [ "$on_merged" -eq 1 ]; then
  git checkout -q main && git pull -q --ff-only
  git log --oneline -1
else
  echo "Warning: this checkout is on '$before', not main; left it alone. Run: git checkout main && git pull --ff-only"
fi
echo "Caezen Home will offer to restart with the new version."
echo "ALL-DONE (merged: ${merged[*]})"
