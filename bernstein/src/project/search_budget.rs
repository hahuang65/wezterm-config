use super::Result;
use rustix::process::{kill_process_group, Pid, Signal};
use std::io::{Read, Seek};
use std::os::unix::process::CommandExt;
use std::process::{Command, Output, Stdio};
use std::sync::OnceLock;
use std::time::{Duration, Instant};
use wait_timeout::ChildExt;

// A launcher process handles one request. Only name discovery opts into the budget.
static DEADLINE: OnceLock<Instant> = OnceLock::new();
const TIMEOUT: &str = "Project search timed out. Specify a checkout path.";

pub(super) fn start() {
    // Leave time to return partial results before Pi's 15-second command deadline.
    DEADLINE.get_or_init(|| Instant::now() + Duration::from_secs(12));
}

pub(super) fn check() -> Result<()> {
    if DEADLINE.get().is_some_and(|end| Instant::now() >= *end) {
        return Err(TIMEOUT.into());
    }
    Ok(())
}

pub(super) fn output(cmd: &mut Command) -> Result<Output> {
    let Some(end) = DEADLINE.get() else {
        return Ok(cmd.output()?);
    };
    check()?;
    // Anonymous files cannot fill a pipe while we wait for WT or Git to exit.
    let mut stdout = tempfile::tempfile()?;
    let mut stderr = tempfile::tempfile()?;
    let mut child = cmd
        .stdin(Stdio::null())
        .stdout(stdout.try_clone()?)
        .stderr(stderr.try_clone()?)
        .process_group(0)
        .spawn()?;
    let status = match child.wait_timeout(end.saturating_duration_since(Instant::now()))? {
        Some(status) => status,
        None => {
            // The unreaped group leader owns this ID. Stop nested Git processes too.
            kill_process_group(Pid::from_child(&child), Signal::KILL)?;
            child.wait()?;
            return Err(TIMEOUT.into());
        }
    };
    let contents = |file: &mut std::fs::File| -> std::io::Result<Vec<u8>> {
        file.rewind()?;
        let mut bytes = Vec::new();
        file.read_to_end(&mut bytes)?;
        Ok(bytes)
    };
    Ok(Output {
        status,
        stdout: contents(&mut stdout)?,
        stderr: contents(&mut stderr)?,
    })
}
