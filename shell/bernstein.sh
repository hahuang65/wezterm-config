# Source this file in Bash or Zsh.
bernstein() (
  if [ -z "${WEZTERM_PANE:-}" ] || [ "$#" -ne 0 ]; then
    printf '%s\n' 'Usage: run bernstein without arguments in a WezTerm pane.' >&2
    return 1
  fi

  # Ignore the invoking GUI socket. Use WezTerm's standard local Unix server.
  mux() { WEZTERM_UNIX_SOCKET= wezterm --skip-config cli --prefer-mux "$@"; }
  panes=$(mux list --format json) || return 1
  coordinator=$(printf '%s' "$panes" | jq -r '[.[] | select(.workspace == "Bernstein") | .pane_id] | min // empty') || return 1
  if [ -z "$coordinator" ]; then
    coordinator=$(mux spawn --new-window --workspace Bernstein \
      --cwd "$HOME" -- pi --name Bernstein) || return 1
    mux split-pane --pane-id "$coordinator" --right --percent 50 \
      --cwd "$HOME" >/dev/null || return 1
  fi
  mux activate-pane --pane-id "$coordinator" || return 1
  # Ask the originating GUI to display the workspace. The value is base64 for "1".
  printf '\033]1337;SetUserVar=bernstein_focus=MQ==\007'
)
