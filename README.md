# wezterm

My personal configuration for [wezterm](https://wezfurlong.org/wezterm/)
I will do my best to comment the configuration file. Feel free to crib/steal this for your own personal use.

## Usage

Run `./install.sh` from this repository to install Bernstein at `~/.local/bin/bernstein` and link the WezTerm configuration files.
The installer uses `cargo` from your `PATH` and requires a working Rust toolchain.
After updating the checkout, rerun `./install.sh` to refresh the executable and configuration links.

### Switch to an open workspace or tab

Press **Cmd+P** to browse open workspaces, with their tabs indented beneath them.
Use the arrow keys to browse, or type part of a workspace or tab name to filter the same list.
For example, type `wezterm`, select `wezterm / bernstein-roundtrip`, and press **Enter** to return to that tab in its window.
Choose the workspace name alone to switch without selecting a particular tab, or press **Esc** to cancel.
When you open the picker, `● working` marks a tab where a Bernstein-launched Pi is handling a request, even if another pane has focus.
Reopen the picker to refresh the labels.
Pi sessions started before activity reporting was added do not report their status.
The picker lists existing workspaces and tabs known to this GUI.
It does not open a checkout or start Pi.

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

### Bernstein

`./install.sh` installs Bernstein but does not start it.
Include `~/.local/bin` on the `PATH` used by your shell and Pi, then run `command -v bernstein` to check that the shell can find it.
If you previously sourced `bernstein.sh` from your shell startup file, remove that line and start a fresh shell.

To try a worktree build without installing it, run these commands from the repository root in a shell using this WezTerm config:

```sh
binary=$(python3 -B tests/live/build_binary.py) && export PATH="${binary%/*}:$PATH"
```

The helper builds Bernstein with Cargo and prints the executable path Cargo reports.
Use a native target so the executable can run on this machine.
Start Pi from that shell to give its shell tool the same executable.

Press **Ctrl+Alt+b** to open or return to Bernstein without typing into the current pane.
The `bernstein` executable must be on the WezTerm GUI’s `PATH` for this shortcut.
From an interactive WezTerm shell, you can also run `bernstein` with no arguments.
The first invocation opens a `Bernstein` workspace with one tab: Pi on the left and your default shell on the right, both in your home directory.
Later invocations return to the oldest surviving pane in that workspace (normally the coordinator) without creating more panes.
Reserve the workspace name `Bernstein` for this command.

This requires `wezterm` and `pi` on `PATH` and the WezTerm configuration from this repository.
The command writes its focus request to standard output.
Pi’s shell tool captures that output: it can invoke the launcher, but you should not expect the visible workspace to switch.
`bernstein` starts or reuses WezTerm’s standard local Unix mux server, which owns the Pi and shell processes.
The invoking GUI uses WezTerm’s built-in `cli proxy` to display the workspace so input and pane updates can flow at the same time.
Ordinary WezTerm startup does not connect to Bernstein.

If an existing GUI still shows two blank panes after updating, run `wezterm start --always-new-process` from a working shell, then type `bernstein` in the new window.
WezTerm keeps previously registered connections on config reload; a fresh GUI uses the new connection settings without restarting Pi or the mux server.

To open a Git checkout from a WezTerm shell, run `bernstein open <directory>`.
This command uses `wt list --all --json` in that directory and requires WT (`wt`) and Neovim (`nvim`) on `PATH`.
A freshly initialized local repository without a commit or remote opens on its current branch without changing Git or WT.
This includes a primary checkout created with `git init --separate-git-dir`.
A linked worktree opens as a tab in its originating project’s workspace, not as a separate workspace.
The workspace uses WT’s project name, and the tab shows the branch without a leading `hh/`.
For example, `hh/bernstein-roundtrip` appears as `bernstein-roundtrip` alongside `main` in the `wezterm` workspace.

A new checkout tab starts Pi on the left, with your shell above Neovim on the right, all in the checkout root.
Bernstein requests equal columns and gives Neovim 75% of the right column’s rows when it creates the split.
WezTerm controls the sizes after that.
If the project workspace has a running checkout Pi, `open` focuses that pane even after you split the tab or move Pi away from the left edge.
Without a live worker, `open` reuses a tab whose leftmost pane is at the checkout root, preserving its title, layout, and running programs.
Bernstein checks the invoking GUI as well as the mux server, so a GUI-local shell tab stays local and shell-only.

#### Open a project by asking Bernstein

From the coordinator Pi, ask **“Open Atlas”** to switch to an existing Git checkout, or give a path such as `~/Downloads/Atlas`.
Bernstein looks for an exact folder name or `wt.project` name under `~/.dotfiles` and `~/Projects` first, including nested project folders.
It searches `~/Downloads` only after a complete search of both preferred locations finds no match.
If the preferred search is incomplete, Bernstein shows any matches it found with a warning, or asks for an exact path.
`~/Projects` and `~/Downloads` can themselves match as checkouts without hiding projects inside them.
`~/.dotfiles` remains a container for its projects.
Discovery skips hidden and symlinked child directories, except that it checks initialized dotfiles submodules registered under hidden paths.
It continues into visible child directories to find independent projects inside other checkouts.
For each matching project, WT lists its linked worktrees.
An explicit path bypasses the name search and must point to the checkout root, not a directory inside it.

With multiple matches, choose a branch and path in the coordinator before anything opens.
If a directory cannot be searched or WT rejects a checkout, Bernstein shows the warning and asks before opening even a single remaining match.
Canceling, finding no match, or selecting a checkout whose project name, root, or branch has changed leaves you in Bernstein.
Asking again for the same checkout reuses its existing tab.
This action does not initialize a directory, clone a repository, or send an assignment.
Use a coordinator started by a build that includes the `bernstein_open` tool, with that `bernstein` executable on its `PATH`.

#### Ask a checkout Pi to do work

Open a checkout with `bernstein open <directory>`, return to Bernstein, and ask **“Have the `wezterm` checkout tell me which branch it’s on.”**
Use your WT project name in place of `wezterm`.
If several checkouts are open for that project, choose a path in the coordinator before it sends anything.
A busy Pi finishes its current work before taking the labeled assignment as a follow-up.
Bernstein waits for that assignment’s ordinary reply and shows it with the checkout label without switching tabs.

The coordinator and worker must have been started by an assignment-capable Bernstein build.
It loads its bundled Pi extensions only in the panes it creates, not in your global Pi configuration.
It does not retrofit existing Pi processes, start a replacement worker, or type commands into a shell-only tab.
The worker keeps its existing conversation and tools.
Assignments use a private local socket, with one outstanding request and no persisted job queue.
Press Escape to stop waiting in the coordinator.
This does not recall a sent assignment or free its slot: Bernstein refuses another assignment until the worker settles or its session ends.

To check reconnect on macOS:

1. Run `bernstein`, then run `echo $$` in its right-hand shell and note the shell process ID.
2. Quit the WezTerm GUI with **Cmd+Q**. Do not close the panes or exit their programs.
3. Open WezTerm again and run `bernstein`. The Pi conversation should still be there, and `echo $$` in the right pane should print the same ID.

Only server-owned panes survive quitting the GUI.
Stopping the mux server or rebooting ends the session.

### Testing Bernstein

Both test commands require `python3` and a Rust toolchain with `cargo` on `PATH`.
Run `bash tests/config_test.sh` for the executable’s mux commands and the WezTerm config checks.
Run the end-to-end tests in a macOS desktop session with Python 3, Pi, Bash, Git, WT, Neovim, and `lsof` available.
Leave the desktop idle and let the disposable WezTerm GUI stay frontmost while the tests run.
The suite checks macOS foreground focus when selecting an invoking shell; it does not bring the GUI to the front for you.
The test requires `wezterm`, `wezterm-gui`, and `wezterm-mux-server` on `PATH`.
If any are missing and WezTerm is installed in `/Applications`, run `export PATH="/Applications/WezTerm.app/Contents/MacOS:$PATH"` before building and testing:

```sh
python3 -B tests/live/reconnect.py
```

The live suite builds the executable with the same helper and uses disposable GUI instances, temporary homes, and private mux servers.
It opens a primary checkout and a linked worktree, verifies both layouts and working directories, and checks that returning to the primary preserves the pane and process IDs.
It checks normal startup, the initial Pi/shell split, return to the existing tab, and the same Pi and shell processes after GUI quit and reconnect.
It checks that a command result in the coordinator’s conversation is visible in the left pane both before quit and after reconnect.
It also runs `bernstein` through Pi’s shell tool without a model call and checks the captured-output focus limitation.
The assignment tests use real interactive Pi sessions and a scripted model on loopback, without provider credentials.
The interrupt test uses two checkout workers to verify that stopping the coordinator’s wait does not let the second worker start early.
The worker runs `git branch --show-current` in its checkout.
The suite checks idle delivery, a follow-up during a human turn, and explicit selection between two open checkouts.
Installer tests use temporary homes; they do not replace your Bernstein executable or change your WezTerm configuration.

For each new slice, turn the user-facing manual check into an automated regression test.
Use the fast process tests for command behavior and the live test when the result depends on what WezTerm or Pi actually does.
