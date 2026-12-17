mod discovery;
mod open;
mod search_budget;
mod session;
pub(super) use discovery::choices;

use super::{mux, output};
pub(super) use open::{open, open_choice, verify_choice, Mode};
use percent_encoding::percent_decode_str;
use serde::Deserialize;
use std::collections::{BTreeMap, BTreeSet};
use std::os::unix::ffi::OsStrExt;
use std::path::{Path, PathBuf};
use std::process::Command;

type Result<T> = std::result::Result<T, Box<dyn std::error::Error>>;

#[derive(Deserialize)]
struct Project {
    name: String,
    root: Option<PathBuf>,
}

#[derive(Deserialize, serde::Serialize)]
struct Checkout {
    path: PathBuf,
    branch: String,
    #[serde(default, skip_serializing)]
    managed: bool,
    #[serde(skip_serializing)]
    task: Option<String>,
}

impl Checkout {
    fn managed_task(&self) -> Option<&str> {
        self.task.as_deref().filter(|_| self.managed)
    }
}

#[derive(Deserialize)]
struct Inventory {
    project: Project,
    worktrees: Vec<Checkout>,
}

fn wt_inventory(directory: &Path) -> Result<Inventory> {
    use discovery::UnbornReason;
    let mut wt = Command::new("wt");
    wt.current_dir(directory).args(["list", "--all", "--json"]);
    let mut listing = search_budget::output(&mut wt)?;
    let mut folder_inventory = None;
    if !listing.status.success()
        && String::from_utf8_lossy(&listing.stderr)
            .trim_end()
            .ends_with("Set git config wt.project to a short, safe project name.")
    {
        folder_inventory = discovery::unborn(directory, UnbornReason::FolderLabel)?;
        if let Some(fresh) = &folder_inventory {
            // Retry WT with the folder label only for this process. Let WT check every other setting.
            let n: usize = std::env::var("GIT_CONFIG_COUNT")
                .unwrap_or_else(|_| "0".into())
                .parse()?;
            wt.env(
                "GIT_CONFIG_COUNT",
                n.checked_add(1)
                    .ok_or("invalid Git config count")?
                    .to_string(),
            )
            .env(format!("GIT_CONFIG_KEY_{n}"), "wt.project")
            .env(format!("GIT_CONFIG_VALUE_{n}"), &fresh.project.name);
            listing = search_budget::output(&mut wt)?;
        }
    }
    if !listing.status.success() {
        let diagnostic = String::from_utf8_lossy(&listing.stderr);
        // WT has no typed error for these two layouts. Verify the layout before accepting either fallback.
        if diagnostic
            .trim_end()
            .ends_with("an initial commit is required.")
        {
            if let Some(before) = folder_inventory {
                // WT checked the temporary label, not the branch we read before the retry.
                return discovery::unborn(directory, UnbornReason::FolderLabel)?
                    .filter(|after| {
                        after.project.name == before.project.name
                            && after.worktrees.first().map(|w| &w.path)
                                == before.worktrees.first().map(|w| &w.path)
                    })
                    .ok_or_else(|| "Checkout changed during WT label retry. Search again.".into());
            }
            if let Some(inventory) = discovery::unborn(directory, UnbornReason::MissingBase)? {
                return Ok(inventory);
            }
        }
        if diagnostic.trim_end().ends_with(
            "git --no-pager failed (exit 128). Check repository access and state, then retry.",
        ) {
            if let Some(inventory) = discovery::unborn(directory, UnbornReason::SeparateMetadata)? {
                return Ok(inventory);
            }
        }
        return Err(format!("wt: {}: {}", listing.status, diagnostic.trim()).into());
    }
    Ok(serde_json::from_slice(&listing.stdout)?)
}

fn resolve(directory: &Path) -> Result<(Project, Checkout)> {
    let directory = directory.canonicalize()?;
    let inventory = wt_inventory(&directory)?;
    let checkout = inventory
        .worktrees
        .into_iter()
        .filter(|worktree| directory.starts_with(&worktree.path))
        .max_by_key(|worktree| worktree.path.components().count())
        .ok_or("directory is not part of a listed checkout")?;
    Ok((inventory.project, checkout))
}

fn pane_id(cmd: &mut Command) -> Result<u64> {
    Ok(std::str::from_utf8(&output(cmd)?)?.trim().parse()?)
}

#[derive(Deserialize)]
struct ProjectPane {
    workspace: String,
    window_id: u64,
    pane_id: u64,
    left_col: usize,
    cwd: Option<String>,
}

impl ProjectPane {
    fn directory(&self) -> Option<PathBuf> {
        let file_path = self
            .cwd
            .as_deref()
            .and_then(|s| s.strip_prefix("file://"))
            .and_then(|s| s.find('/').map(|index| &s[index..]))?;
        let bytes = percent_decode_str(file_path).collect::<Vec<_>>();
        Some(PathBuf::from(std::ffi::OsStr::from_bytes(&bytes)))
    }

    fn is_at(&self, path: &Path) -> bool {
        self.directory().is_some_and(|cwd| {
            cwd == path || cwd.canonicalize().is_ok_and(|physical| physical == path)
        })
    }
}

fn shell_and_editor(project: &Project, checkout: &Checkout, window: Option<u64>) -> Result<u64> {
    let mut spawn = mux();
    spawn.arg("spawn");
    if let Some(id) = window {
        spawn.args(["--window-id", &id.to_string()]);
    } else {
        spawn.args(["--new-window", "--workspace", &project.name]);
    }
    let shell = pane_id(spawn.arg("--cwd").arg(&checkout.path))?;
    if window.is_some() {
        // An attached GUI first sizes the new tab as a single pane. Let it select
        // that pane before asking the server to divide its width.
        output(mux().args(["activate-pane", "--pane-id", &shell.to_string()]))?;
        wait_for_client(shell)?;
    }
    output(
        mux()
            .args([
                "split-pane",
                "--pane-id",
                &shell.to_string(),
                "--bottom",
                "--percent",
                "75",
                "--cwd",
            ])
            .arg(&checkout.path)
            .args(["--", "nvim"]),
    )?;
    Ok(shell)
}

fn create(
    project: &Project,
    checkout: &Checkout,
    window: Option<u64>,
    session: Option<&session::Saved>,
    server: Option<&Path>,
    revalidate: impl FnOnce() -> Result<()>,
) -> Result<u64> {
    if let Some(saved) = session {
        saved.lookup_dir()?;
    }
    let worker = super::pi::worker()?;
    let shell = shell_and_editor(project, checkout, window)?;
    // Give focus to Pi with the final split instead of racing the GUI's split focus.
    let mut split = mux();
    split
        .args([
            "split-pane",
            "--pane-id",
            &shell.to_string(),
            "--left",
            "--top-level",
            "--percent",
            "50",
            "--cwd",
        ])
        .arg(&checkout.path)
        .args(["--", "/usr/bin/env"])
        .arg(super::executable_env()?)
        .args(["pi", "-e"])
        .arg(worker);
    revalidate()?;
    if session::saved(checkout, session.is_some())?.as_ref() != session {
        return Err("Saved Pi conversation changed before startup. Search again.".into());
    }
    let pane = if let Some(saved) = session {
        saved.resume_args(&mut split)?;
        let server = server.ok_or("Cannot confirm saved Pi startup without the WezTerm socket")?;
        let pane = pane_id(&mut split)?;
        saved
            .confirm_start(server, pane, &checkout.path)
            .map_err(|reason| format!("{reason} in pane {pane}; no assignment sent"))?;
        pane
    } else {
        pane_id(&mut split)?
    };
    title_tab(checkout, pane)
}

fn title_tab(checkout: &Checkout, pane: u64) -> Result<u64> {
    let branch = checkout
        .branch
        .strip_prefix("hh/")
        .unwrap_or(&checkout.branch);
    let label = if branch.is_empty() {
        "detached"
    } else {
        branch
    };
    output(mux().args(["set-tab-title", "--pane-id", &pane.to_string(), "--", label]))?;
    Ok(pane)
}

#[derive(Deserialize)]
struct Client {
    focused_pane_id: Option<u64>,
    pid: u32,
}

fn clients() -> Result<Vec<Client>> {
    Ok(serde_json::from_slice(&output(mux().args([
        "list-clients",
        "--format",
        "json",
    ]))?)?)
}

fn wait_for_client(pane: u64) -> Result<()> {
    let deadline = std::time::Instant::now() + std::time::Duration::from_secs(1);
    loop {
        let clients = clients()?;
        if clients.is_empty()
            || clients.iter().any(|c| c.focused_pane_id == Some(pane))
            || std::time::Instant::now() >= deadline
        {
            return Ok(());
        }
        std::thread::sleep(std::time::Duration::from_millis(30));
    }
}

fn inventory(mut endpoint: Command) -> Result<Vec<ProjectPane>> {
    Ok(serde_json::from_slice(&output(
        endpoint.args(["list", "--format", "json"]),
    )?)?)
}

fn find_checkout(panes: &[ProjectPane], project: &Project, checkout: &Checkout) -> Option<u64> {
    panes
        .iter()
        .find(|p| p.workspace == project.name && p.left_col == 0 && p.is_at(&checkout.path))
        .map(|p| p.pane_id)
}

fn endpoint(socket: &Path) -> Command {
    let mut command = Command::new("wezterm");
    command
        .env("WEZTERM_UNIX_SOCKET", socket)
        .args(["--skip-config", "cli", "--no-auto-start"]);
    command
}

// A socket file can outlive its listener. Only treat a failed probe as absent when
// the OS confirms there is no server; a live endpoint's inventory errors still matter.
fn probe_server(socket: &Path) -> Result<Option<Vec<ProjectPane>>> {
    if !socket
        .try_exists()
        .map_err(|e| format!("Cannot inspect mux socket {}: {e}", socket.display()))?
    {
        return Ok(None);
    }
    let response = endpoint(socket)
        .args(["list", "--format", "json"])
        .output()?;
    if response.status.success() {
        return Ok(Some(serde_json::from_slice(&response.stdout)?));
    }
    if std::os::unix::net::UnixStream::connect(socket).is_err_and(|e| {
        matches!(
            e.kind(),
            std::io::ErrorKind::ConnectionRefused | std::io::ErrorKind::NotFound
        )
    }) {
        return Ok(None);
    }
    Err(format!(
        "wezterm list: {}: {}",
        response.status,
        String::from_utf8_lossy(&response.stderr).trim_end()
    )
    .into())
}

fn invoking_gui(socket: Option<&Path>, can_query_server: bool) -> Result<Option<PathBuf>> {
    let Some(socket) = socket.filter(|s| !s.as_os_str().is_empty()) else {
        return Ok(None);
    };
    // GUI shells inherit gui-sock-PID. A standard server shell inherits its sibling sock instead.
    if socket.file_name().is_none_or(|name| name != "sock") {
        return Ok(Some(socket.to_owned()));
    }
    if !can_query_server {
        return Ok(None);
    }
    let attached = clients()?;
    let caller = std::env::var("WEZTERM_PANE")
        .ok()
        .and_then(|s| s.parse::<u64>().ok());
    let client = match attached.as_slice() {
        [only] => Some(only),
        many => many
            .iter()
            .find(|c| caller.is_some() && c.focused_pane_id == caller),
    };
    Ok(client
        .map(|c| socket.with_file_name(format!("gui-sock-{}", c.pid)))
        .filter(|p| p.exists()))
}

fn checkout_metadata(dir: &Path) -> Result<Option<std::process::Output>> {
    match dir.join(".git").symlink_metadata() {
        Err(error) if error.kind() == std::io::ErrorKind::NotFound => return Ok(None),
        result => result?,
    };
    // Git validates both a metadata directory and a worktree's pointer to one.
    let result = search_budget::output(Command::new("git").current_dir(dir).args([
        "rev-parse",
        "--resolve-git-dir",
        ".git",
    ]))?;
    Ok(Some(result))
}

fn has_checkout_metadata(dir: &Path) -> Result<bool> {
    Ok(checkout_metadata(dir)?.is_some_and(|output| output.status.success()))
}

fn retain_project_checkouts(
    project: &str,
    candidates: &mut BTreeMap<PathBuf, Vec<u64>>,
) -> Result<()> {
    let mut verified = BTreeSet::new();
    for dir in candidates.keys() {
        if verified.contains(dir) || !has_checkout_metadata(dir)? {
            continue;
        }
        let inventory = wt_inventory(dir)?;
        if inventory.project.name == project {
            verified.extend(
                inventory
                    .worktrees
                    .into_iter()
                    .filter_map(|w| w.path.canonicalize().ok()),
            );
        }
    }
    candidates.retain(|dir, _| verified.contains(dir));
    Ok(())
}

fn worker_listening(mux_socket: Option<&Path>, pane: u64) -> bool {
    // The coordinator inherits its mux socket. Worker listeners are siblings (see pi/socket.ts).
    mux_socket.is_some_and(|socket| {
        let worker = socket.with_file_name(format!("bs-{pane}.sock"));
        std::os::unix::net::UnixStream::connect(worker).is_ok()
    })
}

// Read-only lookup for the coordinator tool. Never use GUI pane IDs to address a worker.
pub(super) fn targets(project: &str) -> Result<()> {
    let mut roots = BTreeMap::new();
    let mux_socket = std::env::var_os("WEZTERM_UNIX_SOCKET").map(PathBuf::from);
    let mut collect = |panes: Vec<ProjectPane>, server: bool| {
        for pane in panes.into_iter().filter(|p| p.workspace == project) {
            // Keep shell-only checkout tabs discoverable by their left pane. Other panes
            // qualify only with a live worker, not just a shell that changed directory.
            if pane.left_col != 0
                && !(server && worker_listening(mux_socket.as_deref(), pane.pane_id))
            {
                continue;
            }
            if let Some(root) = pane.directory().and_then(|p| p.canonicalize().ok()) {
                let candidates = roots.entry(root).or_insert_with(Vec::new);
                if server {
                    candidates.push(pane.pane_id);
                }
            }
        }
    };
    if let Some(socket) = invoking_gui(mux_socket.as_deref(), true)? {
        collect(inventory(endpoint(&socket))?, false);
    }
    collect(inventory(mux())?, true);
    retain_project_checkouts(project, &mut roots)?;
    println!("{}", serde_json::to_string(&roots)?);
    Ok(())
}
