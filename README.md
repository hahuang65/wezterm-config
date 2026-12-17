# wezterm

My personal configuration for [wezterm](https://wezfurlong.org/wezterm/)
I will do my best to comment the configuration file. Feel free to crib/steal this for your own personal use.

## Usage

Run `./install.sh` to build Bernstein in this checkout and link the WezTerm configuration files.
The installer uses `rustc` and `cargo` from your `PATH` to build `bernstein/target/<host>/release/bernstein`.
It links `~/.config/wezterm/bernstein-bin` to that executable without creating, replacing, or removing `~/.local/bin/bernstein`.
Rerun `./install.sh` after updating or moving the checkout.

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

Press **Ctrl+Alt+b** to open or return to Bernstein without typing into the current pane.
The shortcut runs `~/.config/wezterm/bernstein-bin` directly.
You can run that same path from an interactive WezTerm shell; no `PATH` change is needed.
In the examples below, `bernstein` stands for `~/.config/wezterm/bernstein-bin`, not an older command on your `PATH`.

To try a development build instead, run `binary=$(python3 -B tests/live/build_binary.py) && "$binary"` from the repository root in WezTerm.
A coordinator started by that build uses the same executable for its tools.
The first invocation opens a `Bernstein` workspace with one tab: Pi on the left and your default shell on the right, both in your home directory.
Later invocations return to the oldest surviving pane in that workspace (normally the coordinator) without creating more panes.
Reserve the workspace name `Bernstein` for this command.

This requires `wezterm` and `pi` on `PATH` and the WezTerm configuration from this repository.
The command writes its focus request to standard output.
Pi’s shell tool captures that output: it can invoke the launcher, but you should not expect the visible workspace to switch.
`bernstein` starts or reuses WezTerm’s standard local Unix mux server, which owns the Pi and shell processes.
The invoking GUI uses WezTerm’s built-in `cli proxy` to display the workspace so input and pane updates can flow at the same time.
Ordinary WezTerm startup does not connect to Bernstein.

If an existing GUI still shows two blank panes after updating, run `wezterm start --always-new-process` from a working shell, then press **Ctrl+Alt+b** in the new window.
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
A plain open does not initialize a directory, clone a repository, or send an assignment.

For a saved task, ask **“Resume `attachment-classifier` in its `synthetic-attachments` worktree.”**
Bernstein uses WT to identify the task and its saved Pi conversation.
If you ask for the only managed worktree, the primary checkout is not a candidate.
If multiple tasks match, choose the checkout, not a terminal app.
Bernstein reuses a matching live Bernstein worker or starts Pi in that worktree with the saved session file.
If a backup `.jsonl` file beside the saved conversation has the same session ID, Bernstein refuses to start Pi rather than opening the backup.
Move the backup outside the session directory and try again.
After startup, Bernstein checks the Pi worker’s file and session ID before reporting success.
If the new Pi cannot confirm the saved conversation, Bernstein reports its pane number and sends no work.
The pane stays open for you to inspect or close.
An explicit resume reports a missing or mismatched conversation instead of starting fresh.
An ordinary open can start a new Pi when WT has no saved conversation for the task.
If WT points to a missing file and there is no tab to reuse, Bernstein opens the shell and editor, reports the missing file, and leaves the binding unchanged.
New coordinators invoke the executable that started them by its absolute path for both opening and assignment.
Updating the checkout does not change the extension in a Pi process that is already running.

#### Ask a checkout Pi to do work

Ask **“Fire up the `ai` workspace and investigate why this prompt produced these errors”** and include the prompt and errors.
If you name an existing task or give an exact linked checkout path, Bernstein works there instead of choosing a sibling.
Otherwise, the coordinator compares your request with existing worktree names in the project.
When a name suggests related work, you can reuse that worktree, create a new one, or cancel without dispatching anything.
If none looks related, Bernstein runs `wt new` with a descriptive name without prompting you.
A dirty primary checkout or WT error stops creation; Bernstein does not stash changes or fall back to `main`.
It opens the task checkout in a WezTerm tab and sends the investigation directly to its Pi once.
If the branch or saved conversation changes while Pi starts, Bernstein stops before sending the work.
The receiving worker also checks the selection before it queues the assignment.
For a task Bernstein creates, the worker binds its session to WT before accepting the first assignment.
If you cancel before first delivery, the new worktree can remain without a WT-saved conversation.
A later assignment can use that checkout, but it does not claim or replace a WT binding.
You do not type `/wt` or paste the prompt into a pane.
You see the working Pi, and its reply also goes back to the coordinator.
A checkout clarification selects the destination without dropping the task.

For a background assignment instead, open a checkout with `bernstein open <directory>`, return to Bernstein, and ask **“Have the `wezterm` checkout tell me which branch it’s on.”**
Use your WT project name in place of `wezterm`.
If several checkouts are open for that project, choose a path in the coordinator before it sends anything.
If two or more Pi conversations share that path, choose one by pane number and Pi session ID.
Canceling the picker sends nothing.
A worker that cannot confirm its identity cannot receive a background assignment from this coordinator.
A busy Pi finishes its current work before taking the labeled assignment as a follow-up.
Bernstein waits for that assignment’s ordinary reply and shows it with the checkout label without switching tabs.

Start the coordinator and worker with the same Bernstein build before assigning work.
If an older worker cannot confirm its conversation, Bernstein stops rather than sending the assignment unchecked.
It loads its bundled Pi extensions only in the panes it creates, not in your global Pi configuration.
A background assignment does not start a replacement worker or type commands into a shell-only tab.
Opening with work can create a Bernstein checkout tab when there is no Bernstein worker to receive it.
For explicit resume, the worker must support confirming its session file; Bernstein does not retrofit running Pi processes.
The worker keeps its existing conversation and tools.
Assignments use a private local socket, with one outstanding request and no persisted job queue.
Bernstein records a dispatch attempt in the coordinator’s Pi session before sending it.
Each user message can send at most one assignment, whether visible or in the background.
A repeated tool call cannot send it again or create a retry worktree, even if the reply was lost.
To try again deliberately, ask Bernstein in a new message.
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
