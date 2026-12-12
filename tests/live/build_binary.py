"""Build the worktree launcher and return the executable path reported by Cargo."""

import json
from pathlib import Path
import subprocess


CRATE = Path(__file__).resolve().parents[2] / 'bernstein'


def build_binary():
    result = subprocess.run([
        'cargo', 'build', '--locked', '--manifest-path', str(CRATE / 'Cargo.toml'),
        '--target-dir', str(CRATE / 'target'), '--bin', 'bernstein',
        '--message-format=json-render-diagnostics',
    ], check=True, stdout=subprocess.PIPE, text=True)
    for line in result.stdout.splitlines():
        message = json.loads(line)
        if (message['reason'] == 'compiler-artifact' and message['target']['name'] == 'bernstein'
                and message.get('executable')):
            return Path(message['executable'])
    raise RuntimeError('Cargo did not report a bernstein executable')


if __name__ == '__main__':
    print(build_binary())
