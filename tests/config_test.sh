#!/usr/bin/env bash

set -euo pipefail

readonly REPOSITORY_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
readonly CONFIG_FILE="$REPOSITORY_DIR/config.lua"
readonly WEZTERM_BIN="${WEZTERM_BIN:-wezterm}"

if ! grep -Fq 'config.adjust_window_size_when_changing_font_size = false' "$CONFIG_FILE"; then
  printf 'Expected font-size changes not to resize the WezTerm window.\n' >&2
  exit 1
fi

cargo test --locked --manifest-path "$REPOSITORY_DIR/bernstein/Cargo.toml"
python3 -B -m unittest discover -s "$REPOSITORY_DIR/tests/live" -p 'test_*.py'

if command -v lua >/dev/null 2>&1; then
  lua "$REPOSITORY_DIR/tests/fullscreen_scroll_test.lua" "$CONFIG_FILE"
elif command -v luajit >/dev/null 2>&1; then
  luajit "$REPOSITORY_DIR/tests/fullscreen_scroll_test.lua" "$CONFIG_FILE"
else
  printf 'SKIP: no Lua interpreter; scroll and workspace routing were not tested.\n'
fi

if [[ -x "$WEZTERM_BIN" ]] || command -v "$WEZTERM_BIN" >/dev/null 2>&1; then
  "$WEZTERM_BIN" --config-file "$CONFIG_FILE" show-keys >/dev/null
else
  printf 'SKIP: wezterm is unavailable; semantic checks passed without loading the config.\n'
fi
