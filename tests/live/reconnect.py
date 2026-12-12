"""Build the launcher and exercise it in a disposable macOS desktop session."""

import json
import os
from pathlib import Path
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest

from build_binary import build_binary


FIXTURES = Path(__file__).resolve().parent
ROOT = FIXTURES.parent.parent


def child_search_path(entries):
    # Child processes change to the temporary home; keep the caller's PATH locations.
    return os.pathsep.join(str(Path(entry).absolute()) for entry in entries)


class SearchPathTest(unittest.TestCase):
    def test_relative_tool_is_found_after_child_changes_directory(self):
        with tempfile.TemporaryDirectory() as directory:
            tool = Path(directory) / 'test-tool'
            tool.symlink_to('/bin/pwd')
            caller = Path.cwd()
            try:
                os.chdir(directory)
                path = child_search_path(['.'])
            finally:
                os.chdir(caller)
            subprocess.run([tool.name], cwd=caller, env={'PATH': path},
                           check=True, stdout=subprocess.DEVNULL)


def wait_for(description, probe, seconds=25):
    deadline = time.monotonic() + seconds
    last = None
    while time.monotonic() < deadline:
        try:
            last = probe()
            if last:
                return last
        except subprocess.CalledProcessError as error:
            last = error.stderr
        time.sleep(0.1)
    raise AssertionError(f'Timed out: {description} (last result: {last!r})')


class ReconnectTest(unittest.TestCase):
    def setUp(self):
        self.assertEqual(sys.platform, 'darwin', 'run this GUI acceptance test on macOS')
        search_path = child_search_path(os.get_exec_path())
        for tool in ('cargo', 'pi', 'wezterm', 'wezterm-gui', 'wezterm-mux-server', 'lsof'):
            self.assertIsNotNone(shutil.which(tool, path=search_path), f'missing {tool} on PATH')
        binary = build_binary()
        temp = tempfile.TemporaryDirectory(prefix='bernstein-', dir='/tmp')
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        home = self.root / 'home'
        home.mkdir(mode=0o700)
        self.env = {
            'HOME': str(home), 'PATH': f'{binary.parent}{os.pathsep}{search_path}',
            'SHELL': '/bin/bash', 'LANG': 'en_US.UTF-8',
            'XDG_RUNTIME_DIR': str(self.root / 'runtime'),
            'PI_CODING_AGENT_DIR': str(home / '.pi/agent'),
            'BERNSTEIN_TEST_CONFIG': str(ROOT / 'config.lua'),
            'BERNSTEIN_TEST_DIR': str(self.root),
        }
        Path(self.env['XDG_RUNTIME_DIR']).mkdir(mode=0o700)
        self.addCleanup(self.stop_test_server)

    def stop_test_server(self):
        # Only signal the process that holds THIS private daemon's locked pidfile.
        for pidfile in self.root.rglob('pid'):
            if not pidfile.with_name('sock').is_socket():
                continue
            pid = pidfile.read_text().strip()
            holders = subprocess.run(['lsof', '-t', str(pidfile)], capture_output=True, text=True)
            if pid.isdecimal() and holders.stdout.split() == [pid]:
                os.kill(int(pid), signal.SIGTERM)
                wait_for('private server stopped', lambda: subprocess.run(
                    ['lsof', '-t', str(pidfile)], capture_output=True).returncode == 1)

    def start_gui(self):
        self.app = subprocess.Popen([
            'wezterm-gui', '--config-file', str(FIXTURES / 'gui.lua'), 'start',
            '--always-new-process', '--class', f'BernsteinTest-{self.root.name}',
            '--cwd', self.env['HOME'], '--', '/bin/bash', '--noprofile', '--norc',
        ], env=self.env, cwd=self.env['HOME'])
        self.addCleanup(self.stop_gui, self.app)
        self.gui_socket = wait_for('private GUI socket', lambda: next(
            self.root.rglob(f'gui-sock-{self.app.pid}'), None))
        self.server_socket = self.gui_socket.with_name('sock')
        panes = wait_for('initial local shell', lambda: self.list_panes())
        self.assertEqual([p['workspace'] for p in panes], ['default'])
        self.origin = panes[0]['pane_id']
        self.wait_workspace('default')

    @staticmethod
    def stop_gui(app):
        if app.poll() is None:
            app.terminate()
            app.wait(timeout=10)

    def cli(self, *args, server=False):
        socket = self.server_socket if server else self.gui_socket
        return subprocess.run(['wezterm', '--skip-config', 'cli', '--no-auto-start', *args],
                              env={**self.env, 'WEZTERM_UNIX_SOCKET': str(socket)},
                              check=True, capture_output=True, text=True, timeout=5).stdout

    def list_panes(self, server=False):
        return json.loads(self.cli('list', '--format', 'json', server=server))

    def wait_workspace(self, name):
        def active():
            clients = json.loads(self.cli('list-clients', '--format', 'json'))
            return any(c['pid'] == self.app.pid and c['workspace'] == name for c in clients)
        wait_for(f'GUI {self.app.pid} shows {name}', active)

    def type_command(self, command, pane_id=None):
        target = self.origin if pane_id is None else pane_id
        self.cli('send-text', '--no-paste', '--pane-id', str(target), '--', command + '\r')

    def action(self, name):
        path = self.root / 'gui-action'
        path.with_suffix('.tmp').write_text(name)
        path.with_suffix('.tmp').replace(path)

    def identity(self):
        panes = sorted((p for p in self.list_panes(server=True) if p['workspace'] == 'Bernstein'),
                       key=lambda p: p['left_col'])
        self.assertEqual(len(panes), 2)
        left, right = panes
        self.assertEqual(left['tab_id'], right['tab_id'])
        self.assertEqual(left['left_col'], 0)
        self.assertGreater(right['left_col'], 0)
        self.assertEqual(left['size']['rows'], right['size']['rows'])
        left_cols, right_cols = left['size']['cols'], right['size']['cols']
        self.assertLessEqual(abs(left_cols - right_cols), 0.05 * (left_cols + right_cols),
                             f'pane widths {left_cols} and {right_cols} differ by more than 5% of their total')
        result = []
        for pane, program in ((left, 'pi'), (right, 'bash')):
            def find_process():
                processes = subprocess.check_output([
                    'ps', '-t', Path(pane['tty_name']).name, '-o', 'pid=,comm='], text=True)
                for line in processes.splitlines():
                    pid, command = line.strip().split(maxsplit=1)
                    if Path(command).name.lstrip('-') == program:
                        return int(pid)
                return None
            pid = wait_for(f'live {program} in {pane["tty_name"]}', find_process)
            result.append((pane['tab_id'], pane['pane_id'], pid))
        return result

    def gui_layout(self):
        panes = sorted((p for p in self.list_panes() if p['workspace'] == 'Bernstein'),
                       key=lambda p: p['left_col'])
        self.assertEqual(len(panes), 2)
        return panes

    def wait_conversation(self, left):
        wait_for('conversation marker visible in the coordinator pane', lambda:
                 'bernstein-reconnected' in self.cli('get-text', '--pane-id', str(left['pane_id'])))

    def test_launcher_lifecycle(self):
        self.start_gui()
        self.assertFalse(self.server_socket.exists(), 'normal startup started a server')
        # Cold launch from a fresh shell with no startup files.
        self.type_command('bernstein')
        self.wait_workspace('Bernstein')
        first = self.identity()
        left, _ = self.gui_layout()
        # Pi records !command output in the conversation without calling a model.
        # Split the marker so the echoed input alone cannot satisfy the assertion.
        self.type_command("!printf '%s%s\\n' bernstein- reconnected", left['pane_id'])
        self.wait_conversation(left)

        self.action('default')
        self.wait_workspace('default')
        self.type_command('pi --no-session --no-extensions --no-mcp -e ' +
                          shlex.quote(str(FIXTURES / 'captured.ts')) + ' && touch "$HOME/pi-exited"')
        answer = self.root / 'tool-result.json'
        wait_for('Pi shell tool returned to the originating shell',
                 (Path(self.env['HOME']) / 'pi-exited').exists)
        self.assertEqual(json.loads(answer.read_text()), [
            {'type': 'text', 'text': '\x1b]1337;SetUserVar=bernstein_focus=MQ==\x07'}])
        self.wait_workspace('default')  # Captured stdout did not request a GUI switch.

        self.type_command('bernstein')
        self.wait_workspace('Bernstein')
        self.assertEqual(self.identity(), first, 'returning created new processes')
        self.action('quit')
        self.assertEqual(self.app.wait(timeout=15), 0, 'native GUI quit failed')
        self.assertEqual(self.identity(), first, 'GUI quit terminated server-owned panes')

        self.start_gui()
        self.type_command('bernstein')
        self.wait_workspace('Bernstein')
        self.assertEqual(self.identity(), first, 'new GUI did not reconnect to the same session')
        left, right = self.gui_layout()
        self.wait_conversation(left)
        self.type_command('echo $$ > "$HOME/shell-pid"', right['pane_id'])
        pidfile = Path(self.env['HOME']) / 'shell-pid'
        shell_pid = wait_for('echo $$ in reattached GUI shell',
                             lambda: pidfile.exists() and pidfile.read_text().strip())
        self.assertEqual(int(shell_pid), first[1][2])


if __name__ == '__main__':
    unittest.main(verbosity=2)
