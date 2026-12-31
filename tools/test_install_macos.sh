#!/usr/bin/env bash
# Path from repository root: tools/test_install_macos.sh
# DMG scenarios: copy the app, replace an earlier one, remove it; user data must not change.
# Usage: test_install_macos.sh new.dmg [previous.dmg]
set -euo pipefail

new="$1"
previous="${2:-$1}"
work="$(mktemp -d)"
library="$HOME/Documents/Bibliotheque"
[[ "${CI:-}" == "true" ]] || { echo "Run this on a CI runner or a disposable machine (set CI=true there)."; exit 1; }
[[ ! -e "$library" ]] || { echo "This machine already has a library: nothing was done."; exit 1; }

install() {  # as dragging the app to Applications and choosing Replace
  hdiutil attach "$1" -nobrowse -readonly -mountpoint "$work/volume" >/dev/null
  rm -rf "$work/Bibliotheque.app"
  cp -R "$work/volume/Bibliotheque.app" "$work/"
  hdiutil detach "$work/volume" >/dev/null
}

self_test() {
  local status=0
  "$work/Bibliotheque.app/Contents/MacOS/Bibliotheque" --self-test "$work/selftest.txt" || status=$?
  cat "$work/selftest.txt"
  return $status
}

data() { find "$library" -type f -exec shasum {} + | sort; }

install "$previous"
mkdir -p "$library/bibliothèque"
echo "texte" > "$library/bibliothèque/avoir.txt"
echo "{}" > "$library/index.json"
before="$(data)"

install "$new"
self_test
[[ "$(data)" == "$before" ]] || { echo "User data changed by the upgrade"; exit 1; }

rm -rf "$work/Bibliotheque.app"  # uninstalling is moving the app to the Trash
[[ "$(data)" == "$before" ]] || { echo "User data changed by the removal"; exit 1; }
echo "DMG scenarios passed."
