"""The normal config install also makes the Bernstein command available."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

from install_config import install_in_test_home


ROOT = Path(__file__).resolve().parents[2]


class InstallTest(unittest.TestCase):
    def test_unusable_cargo_fails_before_linking_config(self):
        with tempfile.TemporaryDirectory() as home:
            tools = Path(home) / 'bin'
            tools.mkdir()
            (tools / 'cargo').symlink_to('/usr/bin/false')
            result = subprocess.run([ROOT / 'install.sh'], cwd=ROOT, capture_output=True, text=True,
                                    env={'HOME': home, 'PATH': f'{tools}:{os.defpath}'})
            self.assertNotEqual(result.returncode, 0)
            self.assertIn('Cargo', result.stderr)
            self.assertFalse((Path(home) / '.config/wezterm').exists())

    def test_installs_runnable_bernstein(self):
        with tempfile.TemporaryDirectory(prefix='wezterm install ') as home:
            install_in_test_home(ROOT, {'HOME': home, 'PATH': os.environ['PATH']})
            result = subprocess.run(['bernstein'], cwd=home, capture_output=True, text=True,
                                    env={'HOME': home, 'PATH': str(Path(home) / '.local/bin')})
            self.assertNotEqual(result.returncode, 0)  # Outside a WezTerm pane.
            self.assertIn('Usage (in a WezTerm pane): bernstein', result.stderr)
