use std::collections::hash_map::DefaultHasher;
use std::env;
use std::fs::{self, DirBuilder};
use std::hash::{Hash, Hasher};
use std::io::{self, Write};
use std::os::unix::fs::DirBuilderExt;
use std::path::{Path, PathBuf};

fn materialize(path: &Path, source: &str) -> io::Result<()> {
    let source = source.as_bytes();
    match fs::symlink_metadata(path) {
        Ok(meta) if meta.is_file() && meta.len() <= source.len() as u64 => {
            let cached = fs::read(path)?;
            if cached == source {
                return Ok(());
            }
            // An interrupted write by the old launcher leaves a prefix of the bundled source.
            if !source.starts_with(&cached) {
                return Err(io::Error::other(format!(
                    "unexpected adapter content: {}",
                    path.display()
                )));
            }
        }
        Ok(_) => {
            return Err(io::Error::other(format!(
                "unexpected adapter entry: {}",
                path.display()
            )))
        }
        Err(error) if error.kind() == io::ErrorKind::NotFound => (),
        Err(error) => return Err(error),
    }
    let mut temp =
        tempfile::NamedTempFile::new_in(path.parent().expect("adapter cache directory"))?;
    temp.write_all(source)?;
    temp.as_file().sync_all()?;
    temp.persist(path)?;
    Ok(())
}

// Keep the executable's bundled adapters outside Pi discovery paths.
fn adapter(role: &str, source: &str) -> io::Result<PathBuf> {
    const SOCKET: &str = include_str!("../pi/socket.ts");
    const ACTIVITY: &str = include_str!("../pi/activity.ts");
    let home = env::var_os("HOME").ok_or_else(|| io::Error::other("HOME is not set"))?;
    let mut version = DefaultHasher::new();
    let tasks = (role == "coordinator.ts").then_some(include_str!("../pi/task.ts"));
    (SOCKET, ACTIVITY, tasks, source).hash(&mut version);
    let dir = PathBuf::from(home)
        .join(".cache/bernstein")
        .join(format!("{:016x}", version.finish()));
    DirBuilder::new().recursive(true).mode(0o700).create(&dir)?;
    materialize(&dir.join("socket.ts"), SOCKET)?;
    materialize(&dir.join("activity.ts"), ACTIVITY)?;
    if let Some(tasks) = tasks {
        materialize(&dir.join("task.ts"), tasks)?;
    }
    let path = dir.join(role);
    materialize(&path, source)?;
    Ok(path)
}

pub(super) fn worker() -> io::Result<PathBuf> {
    adapter("worker.ts", include_str!("../pi/worker.ts"))
}

pub(super) fn coordinator() -> io::Result<PathBuf> {
    adapter("coordinator.ts", include_str!("../pi/coordinator.ts"))
}
