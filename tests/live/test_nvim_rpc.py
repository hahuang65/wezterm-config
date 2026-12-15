"""Test the one-shot WezTerm client against Neovim's own, automatically named socket."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from observations import wait_for


HELPER = Path(__file__).resolve().parents[2] / 'nvim_rpc.lua'


@unittest.skipUnless(all(shutil.which(tool) for tool in ('nvim', 'pgrep', 'lsof')), 'requires local Neovim RPC tools')
class EditorRpcTest(unittest.TestCase):
    def test_window_moves_and_edges_without_editor_configuration(self):
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            env = {'HOME': directory, 'PATH': os.environ['PATH'], 'XDG_RUNTIME_DIR': directory}
            editor = subprocess.Popen(['nvim', '--headless', '-u', 'NONE', '-i', 'NONE',
                                       '-c', "call writefile([v:servername], 'address')"], cwd=home, env=env)
            try:
                address = home / 'address'
                socket = wait_for('automatic Neovim socket', lambda: address.exists() and address.read_text().strip())

                def remote(*args):
                    return subprocess.check_output(['nvim', '--server', socket, *args], env=env, text=True, timeout=3).strip()

                def move(key):
                    return subprocess.check_output(['nvim', '-u', 'NONE', '-i', 'NONE', '-l', str(HELPER),
                                                    str(editor.pid), key], env=env, text=True, timeout=3).strip()

                remote('--remote-expr', "execute('rightbelow vsplit')")
                self.assertEqual(move('h'), 'moved')
                self.assertEqual(move('h'), 'edge')
                self.assertEqual(move('l'), 'moved')
                remote('--remote-expr', "execute('aboveleft split')")
                self.assertEqual(move('j'), 'moved')
                self.assertEqual(move('k'), 'moved')
                self.assertEqual(move('k'), 'edge')
                remote('--remote-send', ':qa!<CR>')
                editor.wait(timeout=4)
            finally:
                editor.terminate()
                editor.wait(timeout=4)
