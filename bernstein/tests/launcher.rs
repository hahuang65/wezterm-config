use std::process::Command;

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
