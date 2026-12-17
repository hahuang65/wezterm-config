use super::{
    create, endpoint, find_checkout, has_checkout_metadata, inventory, invoking_gui, mux, output,
    probe_server, resolve, session, worker_listening, Checkout, Project, Result,
};
use base64::{engine::general_purpose::STANDARD, Engine};
use std::io::{self, ErrorKind};
use std::path::{Path, PathBuf};

#[derive(Clone, Copy, PartialEq)]
pub(crate) enum Mode {
    Navigate,
    Work,
    Resume,
}

#[derive(serde::Serialize)]
struct Opened {
    focus: String,
    pane: u64,
    session: Option<session::Saved>,
}

impl Opened {
    fn new(signal: &str, project: &Project, pane: u64, session: Option<session::Saved>) -> Self {
        let workspace = STANDARD.encode(&project.name);
        Self {
            focus: format!("\x1b]1337;SetUserVar={signal}={workspace}\x07"),
            pane,
            session,
        }
    }
}

pub(crate) fn open(directory: &Path) -> Result<()> {
    let (project, checkout) = resolve(directory)?;
    print!(
        "{}",
        open_resolved(project, checkout, Mode::Navigate, || Ok(()))?.focus
    );
    Ok(())
}

fn resolve_choice(
    root: &Path,
    branch: &str,
    expected_project: &str,
    task: Option<&str>,
) -> Result<(Project, Checkout)> {
    let (project, checkout) =
        resolve(root).map_err(|e| format!("Checkout choice is stale: {e}"))?;
    if project.name != expected_project
        || checkout.path != root
        || checkout.branch != branch
        || (task.is_some() && task != checkout.managed_task())
        || !has_checkout_metadata(root)?
    {
        return Err("Checkout choice is stale. Search again.".into());
    }
    Ok((project, checkout))
}

#[derive(serde::Deserialize)]
struct Choice {
    root: PathBuf,
    branch: String,
    project: String,
    task: Option<String>,
    session: Option<session::Saved>,
}

// Read-only: both ends of visible delivery check the same WT selection without opening a pane.
pub(crate) fn verify_choice(json: &str) -> Result<()> {
    let choice: Choice = serde_json::from_str(json)?;
    let task = choice.task.as_deref();
    let (_, checkout) = resolve_choice(&choice.root, &choice.branch, &choice.project, task)?;
    if checkout.managed_task() != task || session::saved(&checkout, false)? != choice.session {
        return Err("Checkout or saved Pi conversation is stale. Search again.".into());
    }
    Ok(())
}

pub(crate) fn open_choice(
    root: &Path,
    branch: &str,
    expected_project: &str,
    mode: Mode,
    task: Option<&str>,
) -> Result<()> {
    let resolve = || resolve_choice(root, branch, expected_project, task);
    let (project, checkout) = resolve()?;
    let opened = open_resolved(project, checkout, mode, || resolve().map(|_| ()))?;
    if mode == Mode::Navigate {
        print!("{}", opened.focus);
    } else {
        println!("{}", serde_json::to_string(&opened)?);
    }
    Ok(())
}

fn open_resolved(
    project: Project,
    checkout: Checkout,
    mode: Mode,
    revalidate: impl Fn() -> Result<()>,
) -> Result<Opened> {
    if project.name == crate::WORKSPACE {
        return Err(format!(
            "{} is reserved for the coordinator. Set wt.project to a different project name.",
            crate::WORKSPACE
        )
        .into());
    }
    let socket = std::env::var_os("WEZTERM_UNIX_SOCKET").map(PathBuf::from);
    let server = socket.as_deref().map(|s| s.with_file_name("sock"));
    // Returning to an existing tab does not read or resume a Pi conversation.
    let session = match mode {
        Mode::Navigate => None,
        Mode::Work | Mode::Resume => session::saved(&checkout, mode == Mode::Resume)?,
    };
    let before_change = || -> Result<()> {
        revalidate()?;
        if mode != Mode::Navigate
            && checkout.managed
            && session::saved(&checkout, mode == Mode::Resume)? != session
        {
            return Err("Saved Pi conversation changed. Search again.".into());
        }
        Ok(())
    };
    // Only server pane IDs address workers. A GUI-local tab is useful for navigation alone.
    let live = server.as_deref().and_then(|s| probe_server(s).transpose());
    if let (Some(server), Some(Ok(panes))) = (&server, &live) {
        let mut unconfirmed = None;
        for worker in panes
            .iter()
            .filter(|p| p.workspace == project.name && p.is_at(&checkout.path))
        {
            let matches = match &session {
                Some(saved) => {
                    match saved.worker_identity(server, worker.pane_id, &checkout.path) {
                        Ok(session::WorkerIdentity::Match) => true,
                        Ok(session::WorkerIdentity::NoMatch) => false,
                        Ok(session::WorkerIdentity::NotListening) => false,
                        Ok(session::WorkerIdentity::Unsupported) => {
                            unconfirmed = Some((worker.pane_id, "unsupported"));
                            continue;
                        }
                        Err(e)
                            if e.downcast_ref::<io::Error>().is_some_and(|err| {
                                matches!(err.kind(), ErrorKind::WouldBlock | ErrorKind::TimedOut)
                            }) =>
                        {
                            unconfirmed = Some((worker.pane_id, "timed out"));
                            continue;
                        }
                        Err(e) => return Err(e),
                    }
                }
                None => worker_listening(Some(server), worker.pane_id),
            };
            if !matches {
                continue;
            }
            before_change()?;
            output(endpoint(server).args([
                "activate-pane",
                "--pane-id",
                &worker.pane_id.to_string(),
            ]))?;
            return Ok(Opened::new(
                "bernstein_project",
                &project,
                worker.pane_id,
                session,
            ));
        }
        if let Some((pane, reason)) = unconfirmed {
            return Err(format!("Pi identity check {reason} in pane {pane}. No matching worker confirmed; no new Pi started.").into());
        }
    }
    let gui = socket.as_deref().filter(|_| mode == Mode::Navigate);
    if let Some(socket) = invoking_gui(gui, matches!(live, Some(Ok(_))))? {
        if let Some(id) = find_checkout(&inventory(endpoint(&socket))?, &project, &checkout) {
            before_change()?;
            output(endpoint(&socket).args(["activate-pane", "--pane-id", &id.to_string()]))?;
            return Ok(Opened::new("bernstein_visible_project", &project, id, None));
        }
    }
    let panes = match live {
        Some(result) => result?,
        None => {
            before_change()?; // This inventory may start the mux.
            inventory(mux())?
        }
    };
    let window = panes
        .iter()
        .find(|p| p.workspace == project.name)
        .map(|p| p.window_id);
    let existing = find_checkout(&panes, &project, &checkout);
    before_change()?;
    let start = |saved: Option<&session::Saved>| {
        create(
            &project,
            &checkout,
            window,
            saved,
            server.as_deref(),
            &revalidate,
        )
    };
    let pane = if let Some(id) = existing.filter(|_| mode == Mode::Navigate) {
        output(mux().args(["activate-pane", "--pane-id", &id.to_string()]))?;
        id
    } else if mode == Mode::Navigate {
        let saved = match session::inspect(&checkout)? {
            session::Conversation::MissingFile => {
                let shell = super::shell_and_editor(&project, &checkout, window)?;
                revalidate()?;
                super::title_tab(&checkout, shell)?;
                output(mux().args(["activate-pane", "--pane-id", &shell.to_string()]))?;
                eprintln!("The saved Pi conversation file is missing. Opened the shell and editor without starting Pi.");
                return Ok(Opened::new("bernstein_project", &project, shell, None));
            }
            session::Conversation::Unbound => None,
            session::Conversation::Ready(saved) => Some(saved),
        };
        start(saved.as_ref())?
    } else {
        start(session.as_ref())?
    };
    Ok(Opened::new("bernstein_project", &project, pane, session))
}
