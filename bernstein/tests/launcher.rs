use std::process::Command;

#[test]
fn adapter_cache_recovers_after_incomplete_writes() {
    let status = Command::new("python3")
        .args([
            "-B",
            "../tests/adapter_cache_test.py",
            env!("CARGO_BIN_EXE_bernstein"),
        ])
        .status()
        .expect("run adapter cache tests in Python");
    assert!(status.success());
}

#[test]
fn fresh_shell_opens_and_reuses_workspace() {
    let status = Command::new("bash")
        .args([
            "../tests/bernstein_test.sh",
            env!("CARGO_BIN_EXE_bernstein"),
        ])
        .status()
        .expect("run launcher test in bash");
    assert!(status.success());
}
