mod pi;
mod project;

use serde::Deserialize;
use std::env;
use std::io;
use std::process::{Command, ExitCode, Stdio};

const WORKSPACE: &str = "Bernstein";

#[derive(Deserialize)]
struct Pane {
    workspace: String,
    pane_id: u64,
}

fn mux() -> Command {
    let mut cmd = Command::new("wezterm");
    // Target the standard local server rather than the calling GUI's socket.
    cmd.env_remove("WEZTERM_UNIX_SOCKET")
        .args(["--skip-config", "cli", "--prefer-mux"]);
    cmd
}

fn output(cmd: &mut Command) -> io::Result<Vec<u8>> {
    let result = cmd.stderr(Stdio::inherit()).output()?;
    if !result.status.success() {
        return Err(io::Error::other(format!(
            "{}: {}",
            cmd.get_program().to_string_lossy(),
            result.status
        )));
    }
    Ok(result.stdout)
}

fn home() -> io::Result<std::path::PathBuf> {
    env::var_os("HOME")
        .map(Into::into)
        .ok_or_else(|| io::Error::other("HOME is not set"))
}

fn create_workspace() -> Result<u64, Box<dyn std::error::Error>> {
    let home = home()?;
    // The mux may already be running with a different PATH from this launcher.
    let mut executable = std::ffi::OsString::from("BERNSTEIN_EXECUTABLE=");
    executable.push(env::current_exe()?);
    let spawned = output(
        mux()
            .args(["spawn", "--new-window", "--workspace", WORKSPACE, "--cwd"])
            .arg(&home)
            .args(["--", "/usr/bin/env"])
            .arg(executable)
            .args(["pi", "--name", WORKSPACE, "-e"])
            .arg(pi::coordinator()?),
    )?;
    let pane_id = std::str::from_utf8(&spawned)?.trim().parse::<u64>()?;
    output(
        mux()
            .args([
                "split-pane",
                "--pane-id",
                &pane_id.to_string(),
                "--right",
                "--percent",
                "50",
                "--cwd",
            ])
            .arg(&home),
    )?;
    Ok(pane_id)
}

fn coordinator() -> Result<(), Box<dyn std::error::Error>> {
    let listing = output(mux().args(["list", "--format", "json"]))?;
    let panes: Vec<Pane> = serde_json::from_slice(&listing)?;
    let oldest = panes
        .iter()
        .filter(|p| p.workspace == WORKSPACE)
        .map(|p| p.pane_id)
        .min();
    let pane_id = match oldest {
        Some(id) => id,
        None => create_workspace()?,
    };
    output(mux().args(["activate-pane", "--pane-id", &pane_id.to_string()]))?;
    print!("\x1b]1337;SetUserVar=bernstein_focus=MQ==\x07");
    Ok(())
}

fn run() -> Result<(), Box<dyn std::error::Error>> {
    const USAGE: &str = "Usage (in a WezTerm pane): bernstein | bernstein open <directory> | bernstein checkouts <project-or-path>";
    let args: Vec<_> = env::args_os().skip(1).collect();
    if env::var_os("WEZTERM_PANE").is_none_or(|v| v.is_empty()) {
        return Err(USAGE.into());
    }
    match args.as_slice() {
        [] => coordinator(),
        [cmd, directory] if cmd == "open" => project::open(directory.as_ref()),
        [cmd, path, branch, project] if cmd == "open-choice" => project::open_choice(
            path.as_ref(),
            branch.to_str().ok_or("invalid branch")?,
            project.to_str().ok_or("invalid project")?,
        ),
        [cmd, query] if cmd == "checkouts" => {
            project::choices(query.to_str().ok_or("invalid project or path")?)
        }
        [cmd, project] if cmd == "targets" => {
            project::targets(project.to_str().ok_or("invalid project name")?)
        }
        _ => Err(USAGE.into()),
    }
}

fn main() -> ExitCode {
    match run() {
        Ok(()) => ExitCode::SUCCESS,
        Err(err) => {
            eprintln!("bernstein: {err}");
            ExitCode::FAILURE
        }
    }
}
