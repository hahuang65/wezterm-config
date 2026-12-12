#!/usr/bin/env bash
# Invoke the built executable from a fresh shell without touching a running terminal.
set -eu
bin_dir=$(dirname "$1")
fixtures=$(cd "$(dirname "$0")/fixtures" && pwd)
export PATH="$fixtures:$bin_dir:$PATH"
[[ $(type -P wezterm) == "$fixtures/wezterm" ]] || { echo 'Missing fake wezterm' >&2; exit 1; }
[[ $(type -P bernstein) == "$1" ]] || { echo "Expected executable: $1" >&2; exit 1; }
export WEZTERM_PANE=1 WEZTERM_UNIX_SOCKET=/test/gui.sock
calls=$(mktemp)
trap 'rm -f "$calls"' EXIT
export calls listing='[{"workspace":"default","pane_id":1}]'

output=$(sh -c 'exec bernstein')
grep -Fxq "spawn --new-window --workspace Bernstein --cwd $HOME -- pi --name Bernstein" "$calls"
grep -Fxq "split-pane --pane-id 7 --right --percent 50 --cwd $HOME" "$calls"
grep -Fxq 'activate-pane --pane-id 7' "$calls"
[[ $output == $'\033]1337;SetUserVar=bernstein_focus=MQ==\a' ]]

# Keep the original coordinator even if the shell was focused most recently.
: > "$calls"
listing='[{"workspace":"Bernstein","pane_id":8},{"workspace":"Bernstein","pane_id":7}]'
output_again=$(sh -c 'exec bernstein')
[[ $output_again == "$output" ]]
grep -Fxq 'activate-pane --pane-id 7' "$calls"
! grep -Eq '^(spawn|split-pane) ' "$calls" || exit 1
