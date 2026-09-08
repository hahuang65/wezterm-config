#!/usr/bin/env bash

set -euo pipefail

readonly REPOSITORY_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
readonly CONFIG_FILE="$REPOSITORY_DIR/config.lua"
readonly WEZTERM_BIN="${WEZTERM_BIN:-wezterm}"

if ! grep -Fq 'config.adjust_window_size_when_changing_font_size = false' "$CONFIG_FILE"; then
  printf 'Expected font-size changes not to resize the WezTerm window.\n' >&2
  exit 1
fi

if [[ -x "$WEZTERM_BIN" ]] || command -v "$WEZTERM_BIN" >/dev/null 2>&1; then
  "$WEZTERM_BIN" --config-file "$CONFIG_FILE" show-keys >/dev/null
else
  printf 'SKIP: wezterm is unavailable; semantic checks passed without loading the config.\n'
fi
