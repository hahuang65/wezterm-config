"""The config installer builds Bernstein without installing a command on PATH."""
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
            sysroot = subprocess.check_output(['rustc', '--print', 'sysroot'], text=True).strip()
            (tools / 'rustc').symlink_to(Path(sysroot) / 'bin/rustc')
            (tools / 'cargo').symlink_to('/usr/bin/false')
            result = subprocess.run([ROOT / 'install.sh'], cwd=ROOT, capture_output=True, text=True,
                                    env={'HOME': home, 'PATH': f'{tools}:{os.defpath}'})
            self.assertNotEqual(result.returncode, 0)
            self.assertIn('Cargo', result.stderr)
            self.assertFalse((Path(home) / '.config/wezterm').exists())

    def test_builds_runnable_bernstein_without_replacing_old_command(self):
        with tempfile.TemporaryDirectory(prefix='wezterm install ') as home:
            previous = Path(home) / '.local/bin/bernstein'
            previous.parent.mkdir(parents=True)
            previous.write_text('previous binary')
            install_in_test_home(ROOT, {'HOME': home, 'PATH': os.environ['PATH']})
            self.assertEqual(previous.read_text(), 'previous binary')
            binary = Path(home) / '.config/wezterm/bernstein-bin'
            self.assertTrue(binary.resolve(strict=True).is_relative_to(ROOT / 'bernstein/target'))
            result = subprocess.run([binary], cwd=home, capture_output=True, text=True,
                                    env={'HOME': home, 'PATH': str(previous.parent)})
            self.assertNotEqual(result.returncode, 0)  # Outside a WezTerm pane.
            self.assertIn('Usage (in a WezTerm pane): bernstein', result.stderr)
