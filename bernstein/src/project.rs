use super::{mux, output};
use base64::{engine::general_purpose::STANDARD, Engine};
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
}

#[derive(Deserialize)]
struct Checkout {
    path: PathBuf,
    branch: String,
}

#[derive(Deserialize)]
struct Inventory {
    project: Project,
    worktrees: Vec<Checkout>,
}

fn wt_inventory(directory: &Path) -> Result<Inventory> {
    let listing = output(
        Command::new("wt")
            .current_dir(directory)
            .args(["list", "--all", "--json"]),
    )?;
    Ok(serde_json::from_slice(&listing)?)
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

    fn is_checkout_at(&self, path: &Path) -> bool {
        // The right shell/editor can change directories independently. Use only the left pane.
        self.left_col == 0
            && self.directory().is_some_and(|cwd| {
                cwd == path || cwd.canonicalize().is_ok_and(|physical| physical == path)
            })
    }
}

fn create(project: &Project, checkout: &Checkout, window: Option<u64>) -> Result<u64> {
    let mut spawn = mux();
    spawn.arg("spawn");
    if let Some(id) = window {
        spawn.args(["--window-id", &id.to_string()]);
    } else {
        spawn.args(["--new-window", "--workspace", &project.name]);
    }
    let pi = pane_id(
        spawn
            .arg("--cwd")
            .arg(&checkout.path)
            .args(["--", "pi", "-e"])
            .arg(super::pi::worker()?),
    )?;
    if window.is_some() {
        // An attached GUI first sizes the new tab as a single pane. Let it select
        // that pane before asking the server to divide its width.
        output(mux().args(["activate-pane", "--pane-id", &pi.to_string()]))?;
        wait_for_client(pi)?;
    }
    let shell = pane_id(
        mux()
            .args([
                "split-pane",
                "--pane-id",
                &pi.to_string(),
                "--right",
                "--percent",
                "50",
                "--cwd",
            ])
            .arg(&checkout.path),
    )?;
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
    let branch = checkout
        .branch
        .strip_prefix("hh/")
        .unwrap_or(&checkout.branch);
    let label = if branch.is_empty() {
        "detached"
    } else {
        branch
    };
    output(mux().args(["set-tab-title", "--pane-id", &pi.to_string(), "--", label]))?;
    Ok(pi)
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
        .find(|p| p.workspace == project.name && p.is_checkout_at(&checkout.path))
        .map(|p| p.pane_id)
}

fn gui(socket: &Path) -> Command {
    let mut command = Command::new("wezterm");
    command
        .env("WEZTERM_UNIX_SOCKET", socket)
        .args(["--skip-config", "cli", "--no-auto-start"]);
    command
}

fn invoking_gui() -> Result<Option<PathBuf>> {
    let Some(socket) = std::env::var_os("WEZTERM_UNIX_SOCKET")
        .filter(|s| !s.is_empty())
        .map(PathBuf::from)
    else {
        return Ok(None);
    };
    // GUI shells inherit gui-sock-PID. A standard server shell inherits its sibling sock instead.
    if socket.file_name().is_none_or(|name| name != "sock") {
        return Ok(Some(socket));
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

fn has_checkout_metadata(dir: &Path) -> Result<bool> {
    if !dir.join(".git").try_exists()? {
        return Ok(false);
    }
    // Git validates both a metadata directory and a worktree's pointer to one.
    let result = Command::new("git")
        .current_dir(dir)
        .args(["rev-parse", "--resolve-git-dir", ".git"])
        .output()?;
    Ok(result.status.success())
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
    if let Some(socket) = invoking_gui()? {
        collect(inventory(gui(&socket))?, false);
    }
    collect(inventory(mux())?, true);
    retain_project_checkouts(project, &mut roots)?;
    println!("{}", serde_json::to_string(&roots)?);
    Ok(())
}

fn request_workspace(signal: &str, project: &Project) {
    let workspace = STANDARD.encode(&project.name);
    print!("\x1b]1337;SetUserVar={signal}={workspace}\x07");
}

pub(super) fn open(directory: &Path) -> Result<()> {
    let (project, checkout) = resolve(directory)?;
    if project.name == super::WORKSPACE {
        return Err(format!(
            "{} is reserved for the coordinator. Set wt.project to a different project name.",
            super::WORKSPACE
        )
        .into());
    }
    if let Some(socket) = invoking_gui()? {
        if let Some(id) = find_checkout(&inventory(gui(&socket))?, &project, &checkout) {
            output(gui(&socket).args(["activate-pane", "--pane-id", &id.to_string()]))?;
            request_workspace("bernstein_visible_project", &project);
            return Ok(());
        }
    }
    let panes = inventory(mux())?;
    let window = panes
        .iter()
        .find(|p| p.workspace == project.name)
        .map(|p| p.window_id);
    let target = match find_checkout(&panes, &project, &checkout) {
        Some(id) => id,
        None => create(&project, &checkout, window)?,
    };
    output(mux().args(["activate-pane", "--pane-id", &target.to_string()]))?;
    request_workspace("bernstein_project", &project);
    Ok(())
}
