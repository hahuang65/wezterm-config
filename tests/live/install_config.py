"""Run the real installer with a disposable HOME and the caller's Rust toolchain."""
import os
from pathlib import Path
import subprocess


def install_in_test_home(repo, env):
    # The test HOME has no version-manager configuration or Cargo registry cache.
    sysroot = subprocess.check_output(['rustc', '--print', 'sysroot'], text=True).strip()
    build_env = {'CARGO_HOME': os.environ.get('CARGO_HOME', str(Path.home() / '.cargo'))}
    if 'CARGO_NET_OFFLINE' in os.environ:
        build_env['CARGO_NET_OFFLINE'] = os.environ['CARGO_NET_OFFLINE']
    subprocess.run([repo / 'install.sh'], cwd=env['HOME'], check=True,
                   env={**build_env, **env, 'PATH': f"{sysroot}/bin{os.pathsep}{env['PATH']}"})
