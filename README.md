# wezterm

My personal configuration for [wezterm](https://wezfurlong.org/wezterm/)
I will do my best to comment the configuration file. Feel free to crib/steal this for your own personal use.

## Usage

Run `./install.sh` from this repository to link the configuration files.

### Bernstein

To enable `bernstein`, add this line to `~/.bashrc` or `~/.zshrc` after running the installer:

```sh
. "$HOME/.config/wezterm/bernstein.sh"
```

From an interactive WezTerm shell, run `bernstein` with no arguments.
The first invocation opens a `Bernstein` workspace with one tab: Pi on the left and your default shell on the right, both in your home directory.
Later invocations return to the oldest surviving pane in that workspace (normally the coordinator) without creating more panes.
Reserve the workspace name `Bernstein` for this command.

This requires `wezterm`, `pi`, and `jq` on PATH and the WezTerm configuration from this repository.
The command writes a workspace-focus request to the terminal, so run it without redirecting its output.
`bernstein` starts or reuses WezTerm’s standard local Unix mux server, which owns the Pi and shell processes.
The invoking GUI attaches to the server and displays the workspace.
Ordinary WezTerm startup does not connect to Bernstein.

To check reconnect on macOS:

1. Run `bernstein`, then run `echo $$` in its right-hand shell and note the shell process ID.
2. Quit the WezTerm GUI with **Cmd+Q**. Do not close the panes or exit their programs.
3. Open WezTerm again and run `bernstein`. The Pi conversation should still be there, and `echo $$` in the right pane should print the same ID.

Only server-owned panes survive quitting the GUI.
Stopping the mux server or rebooting ends the session.
