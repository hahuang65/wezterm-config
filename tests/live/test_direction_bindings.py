"""WezTerm dispatches configured key events in a separately loaded Lua context."""
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[2]
WEZTERM = shutil.which(os.environ.get('WEZTERM_BIN', 'wezterm'))


@unittest.skipUnless(WEZTERM, 'requires WezTerm to export the configured key table')
class DirectionBindingsTest(unittest.TestCase):
    def test_reload_keeps_direction_events_when_other_callbacks_change(self):
        with tempfile.TemporaryDirectory() as temp:
            config = Path(temp) / 'wezterm.lua'
            config.write_text('''local w = require 'wezterm'
local root = assert(os.getenv('CONFIG_ROOT'))
package.path = root .. '/?.lua;' .. package.path
for i = 1, tonumber(os.getenv('OTHER_CALLBACKS')) do w.action_callback(function() end) end
return dofile(root .. '/config.lua')
''')
            def bindings(count):
                output = subprocess.check_output([WEZTERM, '--config-file', config, 'show-keys', '--lua'],
                                                 env={**os.environ, 'HOME': temp, 'CONFIG_ROOT': str(ROOT),
                                                      'OTHER_CALLBACKS': str(count)}, text=True, timeout=10)
                return dict(re.findall(r"key = '([hjkl])', mods = 'ALT\|CTRL', action = act.EmitEvent '([^']+)'", output))

            original = bindings(0)
            self.assertEqual(set(original), set('hjkl'))
            self.assertEqual(len(set(original.values())), 4)
            self.assertEqual(bindings(12), original)
