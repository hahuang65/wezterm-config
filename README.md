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
It uses the running WezTerm instance; it does not start a persistent mux server or change normal terminal startup.
