# wezterm

My personal configuration for [wezterm](https://wezfurlong.org/wezterm/)
I will do my best to comment the configuration file. Feel free to crib/steal this for your own personal use.

## Usage

Run `./install.sh` from this repository to link the configuration files.

### Bernstein

Bernstein is an optional executable, separate from the WezTerm config installer.
To install it from this repository with Cargo, run:

```sh
cargo install --locked --path bernstein --root "$HOME/.local"
```

Include `~/.local/bin` on the `PATH` used by your shell and Pi.
If you previously sourced `bernstein.sh` from your shell startup file, remove that line and start a fresh shell.

To try a worktree build without installing it, run these commands from the repository root in a shell using this WezTerm config:

```sh
binary=$(python3 -B tests/live/build_binary.py) && export PATH="${binary%/*}:$PATH"
```

The helper builds Bernstein with Cargo and prints the executable path Cargo reports.
Use a native target so the executable can run on this machine.
Start Pi from that shell to give its shell tool the same executable.

From an interactive WezTerm shell, run `bernstein` with no arguments.
The first invocation opens a `Bernstein` workspace with one tab: Pi on the left and your default shell on the right, both in your home directory.
Later invocations return to the oldest surviving pane in that workspace (normally the coordinator) without creating more panes.
Reserve the workspace name `Bernstein` for this command.

This requires `wezterm` and `pi` on `PATH` and the WezTerm configuration from this repository.
The command writes its focus request to standard output.
Pi’s shell tool captures that output: it can invoke the launcher, but you should not expect the visible workspace to switch.
`bernstein` starts or reuses WezTerm’s standard local Unix mux server, which owns the Pi and shell processes.
The invoking GUI attaches to the server and displays the workspace.
Ordinary WezTerm startup does not connect to Bernstein.

To check reconnect on macOS:

1. Run `bernstein`, then run `echo $$` in its right-hand shell and note the shell process ID.
2. Quit the WezTerm GUI with **Cmd+Q**. Do not close the panes or exit their programs.
3. Open WezTerm again and run `bernstein`. The Pi conversation should still be there, and `echo $$` in the right pane should print the same ID.

Only server-owned panes survive quitting the GUI.
Stopping the mux server or rebooting ends the session.

### Testing Bernstein

Both test commands require a Rust toolchain with `cargo` on `PATH`.
Run `bash tests/config_test.sh` for the executable’s mux commands and the WezTerm config checks.
Run the end-to-end test in a macOS desktop session with Python 3, Pi, Bash, and `lsof` available.
The test requires `wezterm`, `wezterm-gui`, and `wezterm-mux-server` on `PATH`.
If any are missing and WezTerm is installed in `/Applications`, run `export PATH="/Applications/WezTerm.app/Contents/MacOS:$PATH"` before building and testing:

```sh
python3 -B tests/live/reconnect.py
```

The live test builds the executable with the same helper, then opens two disposable GUI instances in sequence using a temporary home and private mux server.
It checks normal startup, the initial Pi/shell split, return to the existing tab, and the same Pi and shell processes after GUI quit and reconnect.
It checks that a command result in the coordinator’s conversation is visible in the left pane both before quit and after reconnect.
It also runs `bernstein` through Pi’s shell tool without a model call and checks the captured-output focus limitation.
It does not install the executable or change the installed WezTerm configuration.

For each new slice, turn the user-facing manual check into an automated regression test.
Use the fast process tests for command behavior and the live test when the result depends on what WezTerm or Pi actually does.
