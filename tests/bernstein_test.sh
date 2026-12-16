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
fixture_home=$(mktemp -d)
export HOME=$fixture_home
trap 'rm -rf "$fixture_home"; rm -f "$calls"' EXIT
export calls listing='[{"workspace":"default","pane_id":1}]'

output=$(sh -c 'exec bernstein')
coordinator=("$HOME"/.cache/bernstein/*/coordinator.ts)
[[ -f ${coordinator[0]} ]]
grep -Fxq "spawn --new-window --workspace Bernstein --cwd $HOME -- /usr/bin/env BERNSTEIN_EXECUTABLE=$1 pi --name Bernstein -e ${coordinator[0]}" "$calls"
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

# Open the checkout resolved by WT, not the directory of the invoking shell.
checkout=$(cd "$(mktemp -d "${TMPDIR:-/tmp}"'/checkout-"%20.XXXXXXXX')" && pwd -P)
trap 'rm -rf "$fixture_home"; rm -f "$calls"; rmdir "$checkout"' EXIT
export checkout fixture_project=example branch=main
listing='[]'
: > "$calls"
if diagnostic=$(fixture_project=Bernstein bernstein open "$checkout" 2>&1); then
  echo 'Expected open to reject the reserved coordinator workspace' >&2
  exit 1
fi
[[ $diagnostic == *Bernstein*reserved* && ! -s $calls ]]
: > "$calls"
focus=$(bernstein open "$checkout")
grep -Fxq -- '--skip-config cli --no-auto-start list --format json' "$calls"
worker=("$HOME"/.cache/bernstein/*/worker.ts)
[[ -f ${worker[0]} ]]
grep -Fxq "spawn --new-window --workspace example --cwd $checkout" "$calls"
grep -Fxq "split-pane --pane-id 7 --bottom --percent 75 --cwd $checkout -- nvim" "$calls"
grep -Fxq "split-pane --pane-id 7 --left --top-level --percent 50 --cwd $checkout -- pi -e ${worker[0]}" "$calls"
grep -Fxq 'set-tab-title --pane-id 9 -- main' "$calls"
[[ $focus == $'\033]1337;SetUserVar=bernstein_project=ZXhhbXBsZQ==\a' ]]

# A linked checkout belongs to the existing project window, not a second workspace.
export branch=hh/feature
listing='[{"workspace":"example","pane_id":4,"window_id":11,"tab_title":"main","cwd":"file:///somewhere/else","left_col":0}]'
: > "$calls"
bernstein open "$checkout" >/dev/null
grep -Fxq "spawn --window-id 11 --cwd $checkout" "$calls"
grep -Fxq "split-pane --pane-id 7 --bottom --percent 75 --cwd $checkout -- nvim" "$calls"
grep -Fxq "split-pane --pane-id 7 --left --top-level --percent 50 --cwd $checkout -- pi -e ${worker[0]}" "$calls"
grep -Fxq 'set-tab-title --pane-id 9 -- feature' "$calls"
# The last split already focuses Pi. Do not issue a competing focus request.
[[ $(grep '^activate-pane ' "$calls") == 'activate-pane --pane-id 7' ]]

file_url() {
  python3 -c 'from pathlib import Path; import sys; print(Path(sys.argv[1]).absolute().as_uri())' "$1"
}

# Match the checkout, not a shortened branch label or the right shell's current directory.
listing="[{\"workspace\":\"example\",\"pane_id\":14,\"window_id\":11,\"tab_title\":\"feature\",\"cwd\":\"$(file_url "$checkout")\",\"left_col\":0}]"
: > "$calls"
bernstein open "$checkout" >/dev/null
grep -Fxq 'activate-pane --pane-id 14' "$calls"
! grep -Eq '^(spawn|split-pane) ' "$calls" || exit 1

# The shell reports a symlink to the checkout while WT reports its physical path.
alias_dir=$(mktemp -d "${TMPDIR:-/tmp}/alias-%20.XXXXXXXX")
trap 'rm -rf "$fixture_home"; rm -f "$calls" "$alias_dir/worktree"; rmdir "$alias_dir" "$checkout"' EXIT
ln -s "$checkout" "$alias_dir/worktree"
listing="[{\"workspace\":\"example\",\"pane_id\":19,\"window_id\":11,\"cwd\":\"$(file_url "$alias_dir/worktree")\",\"left_col\":0}]"
: > "$calls"
bernstein open "$checkout" >/dev/null
grep -Fxq 'activate-pane --pane-id 19' "$calls"
! grep -Eq '^(spawn|split-pane|set-tab-title) ' "$calls" || exit 1
