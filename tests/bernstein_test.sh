#!/usr/bin/env bash
# Exercise the shell entry point without touching a running terminal.
set -eu
. "$(dirname "$0")/../shell/bernstein.sh"
export WEZTERM_PANE=1
calls=$(mktemp)
trap 'rm -f "$calls"' EXIT
listing='[{"workspace":"default","pane_id":1}]'
wezterm() {
  [[ $1 == cli && $2 == --no-auto-start ]] || return 1
  shift 2
  printf '%s\n' "$*" >> "$calls"
  case $1 in
    list) printf '%s\n' "$listing" ;;
    spawn) printf '7\n' ;;
    split-pane) printf '8\n' ;;
  esac
}

output=$(bernstein)
grep -Fxq "spawn --new-window --workspace Bernstein --cwd $HOME -- pi --name Bernstein" "$calls"
grep -Fxq "split-pane --pane-id 7 --right --percent 50 --cwd $HOME" "$calls"
grep -Fxq 'activate-pane --pane-id 7' "$calls"
[[ $output == $'\033]1337;SetUserVar=bernstein_focus=MQ==\a' ]]

# Keep the original coordinator even if the shell was focused most recently.
: > "$calls"
listing='[{"workspace":"Bernstein","pane_id":8},{"workspace":"Bernstein","pane_id":7}]'
[[ $(bernstein) == "$output" ]]
grep -Fxq 'activate-pane --pane-id 7' "$calls"
! grep -Eq '^(spawn|split-pane) ' "$calls" || exit 1
