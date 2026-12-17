use super::{checkout_metadata, wt_inventory, Checkout, Inventory, Project, Result};
use std::collections::{BTreeMap, BTreeSet};
use std::ffi::OsStr;
use std::fs;
use std::os::unix::ffi::OsStrExt;
use std::path::{Path, PathBuf};
use std::process::Command;

fn git(dir: &Path, args: &[&str]) -> Result<std::process::Output> {
    super::search_budget::output(Command::new("git").current_dir(dir).args(args))
}

fn verified_checkout(dir: &Path) -> Result<bool> {
    match checkout_metadata(dir)? {
        None => Ok(false),
        Some(output) if output.status.success() => Ok(true),
        Some(output) => Err(format!(
            "Cannot validate .git: {}",
            String::from_utf8_lossy(&output.stderr).trim_end()
        )
        .into()),
    }
}

fn config_value(dir: &Path, key: &str) -> Result<Option<String>> {
    let result = git(dir, &["config", "--null", "--get", key])?;
    match result.status.code() {
        Some(0) => Ok(Some(
            String::from_utf8(result.stdout)?
                .strip_suffix('\0')
                .ok_or("Git returned an unterminated config value")?
                .to_owned(),
        )),
        Some(1) => Ok(None),
        _ => Err(String::from_utf8_lossy(&result.stderr).trim().into()),
    }
}

#[derive(Clone, Copy, PartialEq)]
pub(super) enum UnbornReason {
    MissingBase,
    FolderLabel,
    SeparateMetadata,
}

fn git_path(dir: &Path, args: &[&str]) -> Result<PathBuf> {
    let output = git(dir, args)?;
    if !output.status.success() {
        return Err(String::from_utf8_lossy(&output.stderr).trim_end().into());
    }
    Ok(Path::new(OsStr::from_bytes(
        output
            .stdout
            .strip_suffix(b"\n")
            .ok_or("Git returned an unterminated path")?,
    ))
    .canonicalize()?)
}

fn separate_primary(root: &Path) -> Result<bool> {
    if !root.join(".git").is_file() || !verified_checkout(root)? {
        return Ok(false);
    }
    let metadata = git_path(root, &["rev-parse", "--absolute-git-dir"])?;
    let list = git(root, &["worktree", "list", "--porcelain", "-z"])?;
    if !list.status.success() {
        return Ok(false);
    }
    let mut paths = list
        .stdout
        .split(|&b| b == 0)
        .filter_map(|field| field.strip_prefix(b"worktree "));
    // Git reports the metadata directory, not the working root, for this init layout.
    Ok(paths.next() == Some(metadata.as_os_str().as_bytes()) && paths.next().is_none())
}

fn check_separate_settings(root: &Path) -> Result<()> {
    // WT cannot read the primary checkout settings from the reported metadata directory.
    if config_value(root, "wt.remote")?.is_some_and(|v| !v.trim().is_empty()) {
        return Err("Configured wt.remote does not exist.".into());
    }
    if let Some(value) = config_value(root, "wt.base")? {
        let base = value.trim();
        if !base.is_empty()
            && (base.starts_with('-')
                || !git(root, &["check-ref-format", &format!("refs/heads/{base}")])?
                    .status
                    .success())
        {
            return Err("wt.base must name a branch, not an arbitrary revision.".into());
        }
    }
    Ok(())
}

// WT needs an integration branch. An ordinary fresh git init has none yet.
// Only synthesize the single local checkout, never invent a ref or change Git config.
pub(super) fn unborn(dir: &Path, reason: UnbornReason) -> Result<Option<Inventory>> {
    let root = git_path(dir, &["rev-parse", "--show-toplevel"])?;
    if !dir.canonicalize()?.starts_with(&root) {
        return Ok(None);
    }
    let home = super::super::home()?;
    let separate = separate_primary(&root)?;
    if root == home.join(".dotfiles")
        || (!separate && (reason == UnbornReason::SeparateMetadata || !root.join(".git").is_dir()))
    {
        return Ok(None);
    }
    let refs = git(&root, &["show-ref", "--quiet"])?;
    let remote = git(&root, &["remote"])?;
    if refs.status.code() != Some(1) || !remote.status.success() || !remote.stdout.is_empty() {
        return Ok(None);
    }
    let head = git(&root, &["symbolic-ref", "--quiet", "--short", "HEAD"])?;
    if !head.status.success() {
        return Ok(None);
    }
    let basename = root.file_name().unwrap_or_default().to_string_lossy();
    // Discovery compares the raw Git value. Only workspace naming follows WT's trim and basename fallback.
    if separate {
        check_separate_settings(&root)?;
    }
    let configured = config_value(&root, "wt.project")?;
    let wt_name = configured
        .as_deref()
        .map(str::trim)
        .filter(|name| !name.is_empty());
    let folder_label = reason == UnbornReason::FolderLabel
        || (separate && wt_name.is_none() && !safe_name(&basename));
    let name = match (wt_name, folder_label) {
        (Some(_), true) => return Ok(None), // Never mask an invalid explicit wt.project.
        (Some(name), false) => name.to_owned(),
        (None, false) => basename.into_owned(),
        (None, true) => {
            let mut label: String = basename
                .chars()
                .map(|c| {
                    if c.is_ascii_alphanumeric() || c == '_' {
                        c
                    } else {
                        '-'
                    }
                })
                .take(60)
                .collect();
            if !label.starts_with(|c: char| c.is_ascii_alphanumeric()) {
                label.insert_str(0, "git-");
            }
            label
        }
    };
    if !safe_name(&name) {
        return Err("Set git config wt.project to a short, safe project name.".into());
    }
    Ok(Some(Inventory {
        project: Project {
            name,
            root: Some(root.clone()),
        },
        worktrees: vec![Checkout {
            managed: false,
            task: None,
            path: root,
            branch: String::from_utf8(head.stdout)?
                .strip_suffix('\n')
                .ok_or("Git returned an unterminated branch name")?
                .to_owned(),
        }],
    }))
}

fn safe_name(name: &str) -> bool {
    (1..=64).contains(&name.len())
        && name.as_bytes()[0].is_ascii_alphanumeric()
        && name
            .bytes()
            .all(|b| b.is_ascii_alphanumeric() || b"_-".contains(&b))
}

#[derive(serde::Serialize)]
struct Choice {
    project: String,
    #[serde(skip_serializing_if = "Option::is_none")]
    primary: Option<PathBuf>,
    #[serde(skip_serializing_if = "Option::is_none")]
    task: Option<String>,
    #[serde(flatten)]
    checkout: Checkout,
}

#[derive(Default, serde::Serialize)]
struct Discovery {
    checkouts: Vec<Choice>,
    warnings: Vec<String>,
}

fn warn(warnings: &mut Vec<String>, path: &Path, error: impl std::fmt::Display) {
    if warnings.len() < 8 {
        warnings.push(format!("{}: {error}", path.display()));
    } else if warnings.len() == 8 {
        warnings.push("Additional paths could not be searched".into());
    }
}

// Read Git's indexed submodule paths, including those below hidden directories.
// Only enqueue initialized checkouts; never descend into other hidden folders.
fn registered_modules(
    parent: &Path,
    dirs: &mut Vec<PathBuf>,
    warnings: &mut Vec<String>,
) -> Result<()> {
    if !parent.join(".gitmodules").try_exists()? || !verified_checkout(parent)? {
        return Ok(());
    }
    let config = git(
        parent,
        &[
            "config",
            "--null",
            "--no-includes",
            "--file",
            ".gitmodules",
            "--get-regexp",
            r"^submodule\..*\.path$",
        ],
    )?;
    match config.status.code() {
        Some(1) => return Ok(()), // No registered paths.
        Some(0) => (),
        _ => return Err(String::from_utf8_lossy(&config.stderr).trim_end().into()),
    }
    // With --null Git separates key from value by LF and records by NUL.
    let registered: BTreeSet<&[u8]> = config
        .stdout
        .split(|&b| b == 0)
        .filter_map(|record| {
            record
                .iter()
                .position(|&b| b == b'\n')
                .map(|i| &record[i + 1..])
        })
        .collect();
    let listing = git(parent, &["ls-files", "--stage", "-z"])?;
    if !listing.status.success() {
        return Err(String::from_utf8_lossy(&listing.stderr).trim_end().into());
    }
    let physical = parent.canonicalize()?;
    for record in listing
        .stdout
        .split(|&b| b == 0)
        .filter(|row| row.starts_with(b"160000 "))
    {
        super::search_budget::check()?;
        let Some(tab) = record.iter().position(|&b| b == b'\t') else {
            continue;
        };
        let bytes = &record[tab + 1..];
        if !registered.contains(bytes) {
            continue;
        }
        let relative = Path::new(OsStr::from_bytes(bytes));
        if !relative
            .components()
            .all(|c| matches!(c, std::path::Component::Normal(_)))
        {
            continue;
        }
        let path = parent.join(relative);
        match path.canonicalize() {
            Ok(root) if root == physical.join(relative) => match verified_checkout(&root) {
                Ok(true) => dirs.push(path),
                Ok(false) => (),
                Err(error) => warn(warnings, &path, error),
            },
            Err(error) if error.kind() != std::io::ErrorKind::NotFound => {
                warn(warnings, &path, error)
            }
            _ => (),
        }
    }
    Ok(())
}

// All entries expire together at the end of this name search. Never cache a missing or broken checkout.
#[derive(Default)]
struct SearchCheckouts {
    verified: BTreeSet<PathBuf>,
    expanded: BTreeSet<(PathBuf, Vec<u8>)>,
    matches: BTreeMap<PathBuf, Choice>,
}

impl SearchCheckouts {
    fn physical_checkout(&mut self, dir: &Path) -> Result<Option<PathBuf>> {
        if self.verified.contains(dir) {
            return Ok(Some(dir.to_owned()));
        }
        if !verified_checkout(dir)? {
            return Ok(None);
        }
        let path = dir.canonicalize()?;
        self.verified.insert(path.clone());
        Ok(Some(path))
    }

    fn collect(&mut self, dir: &Path, name: &str, warnings: &mut Vec<String>) -> Result<()> {
        let Some(root) = self.physical_checkout(dir)? else {
            return Ok(());
        };
        if dir.file_name() != Some(OsStr::new(name))
            && config_value(&root, "wt.project")?.as_deref() != Some(name)
        {
            return Ok(());
        }
        // WT resolves project identity at the primary checkout, but a relative WT_ROOT depends on cwd.
        let key = if std::env::var_os("WT_ROOT").is_some_and(|p| Path::new(&p).is_relative()) {
            None
        } else {
            let common = git_path(
                &root,
                &["rev-parse", "--path-format=absolute", "--git-common-dir"],
            )?;
            let settings = git(&root, &["config", "--null", "--get-regexp", r"^wt\."])?;
            match settings.status.code() {
                Some(0 | 1) => Some((common, settings.stdout)),
                _ => return Err(String::from_utf8_lossy(&settings.stderr).trim_end().into()),
            }
        };
        if key.as_ref().is_some_and(|k| self.expanded.contains(k)) {
            return Ok(());
        }
        self.collect_inventory(wt_inventory(&root)?, warnings)?;
        if let Some(key) = key {
            self.expanded.insert(key);
        }
        Ok(())
    }

    fn collect_inventory(
        &mut self,
        inventory: Inventory,
        warnings: &mut Vec<String>,
    ) -> Result<()> {
        for checkout in inventory.worktrees {
            super::search_budget::check()?;
            match self.physical_checkout(&checkout.path) {
                Ok(Some(path)) => {
                    let task = checkout.managed_task().map(str::to_owned);
                    self.matches.insert(
                        path.clone(),
                        Choice {
                            project: inventory.project.name.clone(),
                            primary: inventory.project.root.clone().filter(|root| *root != path),
                            task,
                            checkout: Checkout { path, ..checkout },
                        },
                    );
                }
                Ok(None) => (),
                Err(error) => warn(warnings, &checkout.path, error),
            }
        }
        Ok(())
    }
}

fn search(
    roots: &[PathBuf],
    dotfiles: Option<&Path>,
    name: &str,
    warnings: &mut Vec<String>,
) -> Vec<Choice> {
    let mut pending = Vec::new();
    let mut checkouts = SearchCheckouts::default();
    for root in roots {
        match root.try_exists() {
            Ok(true) => pending.push(vec![root.clone()]),
            Ok(false) => (),
            Err(error) => warn(warnings, root, error),
        }
    }
    let mut seen = BTreeSet::new();
    // Share the directory budget: visit one directory per nonempty root on each pass.
    'search: while pending.iter().any(|dirs| !dirs.is_empty()) {
        for dirs in &mut pending {
            let Some(dir) = dirs.pop() else {
                continue;
            };
            if let Err(error) = super::search_budget::check() {
                warn(warnings, &dir, error);
                break 'search;
            }
            if !seen.insert(dir.clone()) {
                continue;
            }
            if seen.len() > 20000 {
                warn(
                    warnings,
                    &dir,
                    "Project search limit reached. Specify a checkout path.",
                );
                break 'search;
            }
            if dotfiles.is_some_and(|root| dir.starts_with(root)) {
                if let Err(error) = registered_modules(&dir, dirs, warnings) {
                    warn(warnings, &dir, error);
                }
            }
            if dotfiles != Some(dir.as_path()) {
                if let Err(error) = checkouts.collect(&dir, name, warnings) {
                    warn(warnings, &dir, error);
                }
            }
            let mut visit = || -> Result<()> {
                for entry in fs::read_dir(&dir)? {
                    super::search_budget::check()?;
                    match entry.and_then(|entry| Ok((entry.file_type()?, entry))) {
                        Ok((kind, entry))
                            if kind.is_dir()
                                && !entry.file_name().as_encoded_bytes().starts_with(b".") =>
                        {
                            dirs.push(entry.path())
                        }
                        Ok(_) => (),
                        Err(error) => warn(warnings, &dir, error),
                    }
                }
                Ok(())
            };
            if let Err(error) = visit() {
                warn(warnings, &dir, error);
            }
        }
    }
    checkouts.matches.into_values().collect()
}

fn path_choices(path: &Path, managed: bool, warnings: &mut Vec<String>) -> Result<Vec<Choice>> {
    let root = path.canonicalize()?;
    let mut inventory = wt_inventory(&root)?;
    if !inventory.worktrees.iter().any(|w| w.path == root) || !verified_checkout(&root)? {
        return Err(format!("Not a Git checkout root: {}", path.display()).into());
    }
    // Only a primary path plus a task selector may expand to sibling checkouts.
    let expand = managed && inventory.project.root.as_ref() == Some(&root);
    inventory
        .worktrees
        .retain(|w| (expand || w.path == root) && (!managed || w.managed_task().is_some()));
    let mut checkouts = SearchCheckouts::default();
    checkouts.verified.insert(root);
    checkouts.collect_inventory(inventory, warnings)?;
    Ok(checkouts.matches.into_values().collect())
}

pub(crate) fn choices(query: &str, managed: bool) -> Result<()> {
    if query.is_empty() {
        return Err("Specify a project name or checkout path.".into());
    }
    let home = super::super::home()?;
    let mut found = Discovery::default();
    found.checkouts = if query.contains('/') || query == "." || query == ".." {
        let path = query
            .strip_prefix("~/")
            .map_or_else(|| PathBuf::from(query), |p| home.join(p));
        path_choices(&path, managed, &mut found.warnings)?
    } else {
        super::search_budget::start();
        let dotfiles = home.join(".dotfiles");
        let preferred = search(
            &[dotfiles.clone(), home.join("Projects")],
            Some(&dotfiles),
            query,
            &mut found.warnings,
        );
        if preferred.is_empty() && found.warnings.is_empty() {
            search(&[home.join("Downloads")], None, query, &mut found.warnings)
        } else {
            preferred
        }
    };
    if managed {
        found.checkouts.retain(|row| row.task.is_some());
    }
    println!("{}", serde_json::to_string(&found)?);
    Ok(())
}
