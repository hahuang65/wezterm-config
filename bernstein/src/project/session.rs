use super::{search_budget, Checkout, Result};
use percent_encoding::{percent_encode, NON_ALPHANUMERIC};
use serde::Deserialize;
use std::fs::{self, File};
use std::io::{BufRead, BufReader, ErrorKind, Read, Write};
use std::os::unix::{fs::MetadataExt, net::UnixStream};
use std::path::{Path, PathBuf};
use std::process::Command;

#[derive(Deserialize)]
struct Binding {
    conversation: Option<PathBuf>,
    worktree: Checkout,
    harness: String,
}

#[derive(Deserialize)]
struct Header {
    #[serde(rename = "type")]
    kind: String,
    cwd: PathBuf,
    id: String,
}

#[derive(Deserialize, serde::Serialize, PartialEq)]
pub(super) struct Saved {
    file: PathBuf,
    id: String,
}

pub(super) enum WorkerIdentity {
    Match,
    NoMatch,
    NotListening,
    Unsupported,
}

impl Saved {
    // A private HEAD request can identify even a busy worker without sending it any input.
    pub(super) fn worker_identity(
        &self,
        mux: &Path,
        pane: u64,
        root: &Path,
    ) -> Result<WorkerIdentity> {
        let dir = mux.parent().ok_or("Missing mux directory")?;
        let meta = dir.metadata()?;
        if meta.uid() != rustix::process::getuid().as_raw() || meta.mode() & 0o077 != 0 {
            return Err("Expected a private WezTerm socket directory".into());
        }
        let mut stream = match UnixStream::connect(dir.join(format!("bs-{pane}.sock"))) {
            Ok(stream) => stream,
            Err(e) if matches!(e.kind(), ErrorKind::NotFound | ErrorKind::ConnectionRefused) => {
                return Ok(WorkerIdentity::NotListening)
            }
            Err(e) => return Err(e.into()),
        };
        let timeout = Some(std::time::Duration::from_secs(1));
        stream.set_read_timeout(timeout)?;
        stream.set_write_timeout(timeout)?;
        write!(stream, "HEAD /session-identity?root={}&file={}&id={} HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\n\r\n",
            percent_encode(root.as_os_str().as_encoded_bytes(), NON_ALPHANUMERIC),
            percent_encode(self.file.as_os_str().as_encoded_bytes(), NON_ALPHANUMERIC),
            percent_encode(self.id.as_bytes(), NON_ALPHANUMERIC))?;
        let mut status = String::new();
        BufReader::new(stream.take(256)).read_line(&mut status)?;
        let mut fields = status.split_ascii_whitespace();
        match (fields.next(), fields.next()) {
            (Some("HTTP/1.1"), Some("204")) => Ok(WorkerIdentity::Match),
            (Some("HTTP/1.1"), Some("409")) => Ok(WorkerIdentity::NoMatch),
            (Some("HTTP/1.1"), Some("400" | "404" | "405")) => Ok(WorkerIdentity::Unsupported),
            _ => Err("Cannot confirm the checkout worker's session identity".into()),
        }
    }

    pub(super) fn confirm_start(&self, server: &Path, pane: u64, root: &Path) -> Result<()> {
        let until = std::time::Instant::now() + std::time::Duration::from_secs(8);
        loop {
            match self.worker_identity(server, pane, root)? {
                WorkerIdentity::Match => return Ok(()),
                WorkerIdentity::NotListening if std::time::Instant::now() < until => {
                    std::thread::sleep(std::time::Duration::from_millis(80));
                }
                _ => return Err("New worker did not confirm the saved Pi conversation".into()),
            }
        }
    }

    pub(super) fn lookup_dir(&self) -> Result<&Path> {
        // Pi treats slashes and the .jsonl suffix as a filename even after --session.
        if self.id.starts_with('-') || self.id.contains(['/', '\\']) || self.id.ends_with(".jsonl")
        {
            return Err("Cannot resume this Pi ID by lookup without risking a new session".into());
        }
        let dir = self.file.parent().ok_or("Missing session directory")?;
        let discoverable = |p: &Path| p.as_os_str().as_encoded_bytes().ends_with(b".jsonl");
        if !discoverable(&self.file) {
            return Err("Pi ID lookup requires a bound .jsonl file".into());
        }
        for entry in fs::read_dir(dir)? {
            let path = entry?.path();
            if path != self.file && discoverable(&path) {
                reject_competing_id(&path, &self.id)?;
            }
        }
        Ok(dir)
    }

    pub(super) fn resume_args(&self, split: &mut Command) -> Result<()> {
        split
            .arg("--session-dir")
            .arg(self.lookup_dir()?)
            .arg("--session")
            .arg(&self.id);
        Ok(())
    }
}

// Fail closed if a sibling's header cannot rule out a competing Pi ID.
fn reject_competing_id(path: &Path, id: &str) -> Result<()> {
    if !path.metadata()?.is_file() {
        return Err("Cannot check Pi ID lookup against a non-regular .jsonl entry".into());
    }
    let mut line = Vec::new();
    BufReader::new(File::open(path)?.take(64 * 1024)).read_until(b'\n', &mut line)?;
    let header: serde_json::Map<String, serde_json::Value> = serde_json::from_slice(&line)
        .map_err(|_| "Cannot rule out an ambiguous Pi ID: unreadable sibling session header")?;
    if header.get("type").and_then(|v| v.as_str()) == Some("session")
        && header.get("id").and_then(|v| v.as_str()) == Some(id)
    {
        return Err(
            "Saved Pi ID is ambiguous. Move the duplicate .jsonl file before opening.".into(),
        );
    }
    Ok(())
}

pub(super) enum Conversation {
    Unbound,
    MissingFile,
    Ready(Saved),
}

fn validate(path: &Path, checkout: &Checkout) -> Result<Conversation> {
    // Only a missing bound file allows navigation to open without Pi.
    if !path.is_absolute() {
        return Err("Saved Pi conversation is not an absolute regular file".into());
    }
    let metadata = match fs::symlink_metadata(path) {
        Err(e) if e.kind() == ErrorKind::NotFound => return Ok(Conversation::MissingFile),
        other => other?,
    };
    if !metadata.is_file() {
        return Err("Saved Pi conversation is not an absolute regular file".into());
    }
    let mut line = String::new();
    BufReader::new(File::open(path)?.take(64 * 1024)).read_line(&mut line)?;
    let header: Header = serde_json::from_str(&line)?;
    if header.kind != "session"
        || header.id.is_empty()
        || header.cwd.canonicalize()? != checkout.path
    {
        return Err("Saved Pi conversation does not belong to this checkout".into());
    }
    Ok(Conversation::Ready(Saved {
        file: path.to_owned(),
        id: header.id,
    }))
}

pub(super) fn inspect(checkout: &Checkout) -> Result<Conversation> {
    if let Some(task) = checkout.managed_task() {
        let result = search_budget::output(Command::new("wt").current_dir(&checkout.path).args([
            "session",
            "inspect",
            task,
            "--harness",
            "pi",
        ]))?;
        if !result.status.success() {
            return Err(format!(
                "Cannot inspect saved Pi conversation: {}",
                String::from_utf8_lossy(&result.stderr).trim()
            )
            .into());
        }
        let binding: Binding = serde_json::from_slice(&result.stdout)?;
        if binding.harness != "pi"
            || binding.worktree.path != checkout.path
            || binding.worktree.branch != checkout.branch
            || binding.worktree.managed_task() != Some(task)
        {
            return Err("Saved worktree choice is stale. Search again.".into());
        }
        if let Some(path) = binding.conversation {
            return validate(&path, checkout)
                .map_err(|e| format!("Cannot resume saved Pi conversation: {e}").into());
        }
    }
    Ok(Conversation::Unbound)
}

pub(super) fn saved(checkout: &Checkout, required: bool) -> Result<Option<Saved>> {
    match inspect(checkout)? {
        Conversation::Ready(saved) => Ok(Some(saved)),
        Conversation::Unbound if !required => Ok(None),
        Conversation::Unbound => {
            Err("No WT-saved Pi conversation for this checkout; no fresh session started".into())
        }
        Conversation::MissingFile => {
            Err("Cannot resume saved Pi conversation: file is missing".into())
        }
    }
}
