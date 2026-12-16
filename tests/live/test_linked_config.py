"""Check an existing symlinked install before and after refreshing its module links."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from install_config import install_in_test_home


ROOT = Path(__file__).resolve().parents[2]
WEZTERM = shutil.which(os.environ.get('WEZTERM_BIN', 'wezterm'))


@unittest.skipUnless(WEZTERM, 'requires WezTerm to load the linked configuration')
class LinkedConfigTest(unittest.TestCase):
    def test_old_links_keep_picker_until_installer_enables_navigation(self):
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            config = home / '.config/wezterm'
            config.mkdir(parents=True)
            (config / 'wezterm.lua').symlink_to(ROOT / 'config.lua')
            (config / 'tab_picker.lua').symlink_to(ROOT / 'tab_picker.lua')
            env = {'HOME': directory, 'PATH': os.environ['PATH'], 'XDG_CONFIG_HOME': str(config.parent),
                   'XDG_DATA_HOME': str(home / 'data')}

            def keys():
                return subprocess.run([Path(WEZTERM).absolute(), '--config-file', str(config / 'wezterm.lua'), 'show-keys', '--lua'],
                                      cwd=home, env=env, capture_output=True, text=True, check=True, timeout=10)

            picker = "key = 'p', mods = 'SUPER', action = act.EmitEvent"
            navigation = "key = 'h', mods = 'ALT|CTRL', action = act.EmitEvent"
            old = keys()
            self.assertIn(picker, old.stdout, old.stderr)
            self.assertNotIn(navigation, old.stdout)
            self.assertIn('install.sh', old.stderr)
            install_in_test_home(ROOT, env)
            self.assertFalse((home / '.local/bin/bernstein').exists(), 'do not install a shell command')
            self.assertFalse((home / 'data/nvim').exists(), 'WezTerm installation must not install editor plugins')
            updated = keys()
            self.assertIn(picker, updated.stdout, updated.stderr)
            self.assertIn(navigation, updated.stdout, updated.stderr)
