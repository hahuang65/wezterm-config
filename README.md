# wezterm

My personal configuration for [WezTerm](https://wezfurlong.org/wezterm/).

## Usage

Run `./install.sh` from this repository to link the configuration files.
If pane navigation is missing from an existing linked checkout, rerun `./install.sh` to link its modules.

### Move between panes and Neovim splits

Use **Ctrl+Alt+h/j/k/l** to move left, down, up, or right in the current tab.
WezTerm checks the foreground program when you press the key; it stores no editor flag or split layout.
For a pane on the standard local Unix mux, it checks the focused terminal’s foreground process group on the server.
In a shell or Pi, the shortcut moves to the adjacent WezTerm pane.
For local Neovim, WezTerm uses the editor’s built-in RPC socket to try `wincmd h/j/k/l`.
If the editor moves, WezTerm leaves pane focus alone; if the editor confirms an edge, WezTerm moves to the adjacent pane.
Terminal-input mode exits to Normal mode before the move. Insert and Visual modes receive the original shortcut.
If no usable socket is found, the key passes through to Neovim; an unconfirmed movement request is never replayed.
The socket lookup uses `pgrep` and `lsof` and checks the socket owner and responding editor PID.
The RPC client uses Neovim 0.10+ in Lua script mode with user configuration disabled.
`install.sh` links the client into the **WezTerm** config directory only. No Neovim plugin, mapping, or restart is required.
