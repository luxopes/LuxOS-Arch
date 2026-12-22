#!/bin/bash
# Ends with 0 when the newest VM tests of the staging channel passed and started after the staging release.
#   scripts/vm-test/require-passed.sh YYYYMMDD-HHMMSS      time of the staging release (UTC)
release=$1
repo=luxopes/LuxOS-Arch

run=$(gh run list -R "$repo" --workflow vm-test.yml --limit 30 --json displayTitle,createdAt,conclusion,url \
    --jq '[.[] | select(.displayTitle == "VM tests (staging)")][0] // empty | "\(.createdAt) \(.conclusion) \(.url)"')
if [[ -z $run ]]; then
    echo "The VM tests of staging have not run yet." >&2
    exit 1
fi
read -r started result url <<<"$run"
if [[ $result != success ]]; then
    echo "The last VM tests did not pass (${result:-still running}): $url" >&2
    exit 1
fi
if [[ $(date -u -d "$started" +%Y%m%d-%H%M%S) < $release ]]; then
    echo "The last VM tests are older than the staging release: $url" >&2
    exit 1
fi
echo "VM tests passed: $url"
