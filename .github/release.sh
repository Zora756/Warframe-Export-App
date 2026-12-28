#!/usr/bin/env bash
# Packs the app and publishes the release for the version named in VERSION.
# If that version's tag already exists, it changes nothing.
set -euo pipefail

version=$(tr -d ' \t\r\n' < VERSION)
[[ $version =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] || { echo "VERSION must look like 0.9.2"; exit 1; }
if [[ $version == 0.* ]]; then
  label="$version beta" tag="v$version-beta" flags=(--prerelease)
else
  label="$version" tag="v$version" flags=()
fi

found=$(git ls-remote --tags "https://github.com/$GITHUB_REPOSITORY.git" "refs/tags/$tag")
if [[ -n $found ]]; then
  echo "$tag already exists. Nothing to do."
  exit 0
fi

has() { grep -qF -- "$2" "$1" || { echo "$1 does not say: $2"; exit 1; }; }
has README.md "Version $label."
has README.txt "WARFRAME EXPORT APP $label"
has "Start Warframe App.cmd" "title Warframe export app $label"
has Warframe-App/app.py "Warframe export app $label is running"
has Warframe-App/page.html ">$label</span>"
has .github/release-notes.md "$label"

title="Version $label"
[[ -s .github/release-title.txt ]] && title=$(head -n 1 .github/release-title.txt)

zip="${RUNNER_TEMP:-/tmp}/Warframe-Export-App.zip"
git archive --format=zip --prefix=Warframe-Export-App/ -o "$zip" HEAD -- . \
  ':(exclude)README.md' ':(exclude).github' ':(exclude)VERSION'

gh release create "$tag" "$zip" --repo "$GITHUB_REPOSITORY" --target "$GITHUB_SHA" \
  --title "$title" --notes-file .github/release-notes.md "${flags[@]}"
