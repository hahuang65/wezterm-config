"""Build the launcher and exercise it in a disposable macOS desktop session."""

from contextlib import contextmanager
import errno
import json
import os
from pathlib import Path
import shlex
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
import unittest

from assignment_case import check_assignment, check_assignment_after_left_split, check_queued_follow_ups
from assignment_interrupt import check_interrupted_assignment
from build_binary import build_binary
from busy_attach import check_busy_attach
from checkout_view import checkout_roles, pane_summary, proportions_ready
from coordinator_marker import MARKER_COMMAND, marker_input_visible
from tab_picker import check_picker_activity, check_tab_picker
from navigation_case import check_jump, check_editor_navigation, check_unclean_editor_exit
from resume_case import check_explicit_linked, check_alias_replay, check_cross_route_replay, check_dispatch_replay, check_missing_file_navigation, check_named_task_by_path, check_unconfirmed_assignment, check_reserved_project, check_resume, check_retry_first_binding, check_stale_startup
from prompt_open import check_open_with_work, check_prompt_open, check_prompt_open_choice, check_reopen_rearranged_worker
from observations import ReadinessTimeout, require_frontmost, wait_for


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
        self.last_gui = {}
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

    def start_gui(self, *, gui_path=None):
        gui_env = self.env if gui_path is None else {**self.env, 'PATH': gui_path}
        self.app = subprocess.Popen([
            shutil.which('wezterm-gui', path=self.env['PATH']), '--config-file', str(FIXTURES / 'gui.lua'), 'start',
            '--always-new-process', '--class', f'BernsteinTest-{self.root.name}',
            '--cwd', self.env['HOME'], '--', '/bin/bash', '--noprofile', '--norc',
        ], env=gui_env, cwd=self.env['HOME'])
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
        panes = json.loads(self.cli('list', '--format', 'json', server=server))
        if not server:
            self.last_gui['panes'] = pane_summary(panes)
        return panes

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
            pid = self.process_id(pane, program)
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

    @staticmethod
    def process_id(pane, program):
        def find_process():
            processes = subprocess.check_output([
                'ps', '-t', Path(pane['tty_name']).name, '-o', 'pid=,comm='], text=True)
            for line in processes.splitlines():
                pid, command = line.strip().split(maxsplit=1)
                if Path(command).name.lstrip('-') == program:
                    return int(pid)
        return wait_for(f'live {program} in {pane["tty_name"]}', find_process)

    def gui_client(self):
        clients = json.loads(self.cli('list-clients', '--format', 'json'))
        client = next((c for c in clients if c['pid'] == self.app.pid), {})
        self.last_gui['client'] = (client.get('workspace'), client.get('focused_pane_id'))
        return client

    @contextmanager
    def checkout_step(self, description):
        try:
            yield
        except (AssertionError, subprocess.SubprocessError) as error:
            # Inspect the independent server endpoint without retrying the failed GUI request.
            try:
                server = pane_summary(self.list_panes(server=True)) if self.server_socket.is_socket() else 'no socket'
            except Exception as probe_error:
                # Diagnostics must not replace the original observation failure.
                server = str(probe_error)
            failure = ReadinessTimeout if isinstance(error, ReadinessTimeout) else self.failureException
            raise failure(f'{description}: {error}\nLast GUI observation: {self.last_gui}\nServer snapshot: {server}') from error

    def select_invoking_shell(self, pane_id):
        require_frontmost(self.app.pid)
        self.cli('activate-pane', '--pane-id', str(pane_id))

        def selected():
            focused = self.gui_client().get('focused_pane_id')
            require_frontmost(self.app.pid)
            return focused == pane_id

        wait_for('invoking shell selected', selected, retry_cli_errors=False)

    def open_checkout(self, directory, pane_id=None, *, capture_output=False):
        with self.checkout_step(f'Open {directory}'):
            if pane_id is not None:
                self.select_invoking_shell(pane_id)
            status = self.root / f'open-status-{time.monotonic_ns()}'
            command = 'bernstein open ' + shlex.quote(str(directory))
            if capture_output:
                command += ' >/dev/null'
            self.type_command(command + '; echo $? > ' + shlex.quote(str(status)), pane_id)
            code = wait_for('bernstein open exit status', lambda: status.exists() and status.read_text().strip())
            self.assertEqual(code, '0', f'bernstein open exited with status {code}')

    def project_tab(self, label, *, seconds=25):
        def selected():
            panes = checkout_roles(self.list_panes(), label)
            client = self.gui_client()
            if (panes and proportions_ready(panes) and client.get('workspace') == 'example'
                    and client.get('focused_pane_id') == panes[0]['pane_id']):
                return panes
        with self.checkout_step(f'Observe {label}'):
            return wait_for(f'GUI shows example / {label}', selected, seconds=seconds, retry_cli_errors=False)

    def checkout_processes(self, panes, directory, *, server=None):
        if server is None:
            label = panes[0]['tab_title']
            server = wait_for(f'server layout for {label}', lambda: checkout_roles(self.list_panes(server=True), label))
        result = []
        # Pane IDs belong to one endpoint. Divider coordinates can change between observations.
        for pane, remote, program in zip(panes, server, ('pi', 'bash', 'nvim')):
            pid = self.process_id(remote, program)
            cwd = subprocess.check_output(['lsof', '-a', '-p', str(pid), '-d', 'cwd', '-Fn'], text=True)
            self.assertIn(f'n{directory}', cwd.splitlines())
            result.append((pane['tab_id'], pane['pane_id'], remote['tab_id'], remote['pane_id'], pid))
        return result

    def primary_checkout(self):
        for tool in ('git', 'wt', 'nvim'):
            self.assertIsNotNone(shutil.which(tool), f'missing {tool} on PATH')
        primary = self.root / 'project checkouts' / 'example'
        subprocess.run(['git', 'init', '-q', '-b', 'main', str(primary)], env=self.env, check=True)
        subprocess.run(['git', '-C', str(primary), '-c', 'user.name=Fixture', '-c', 'user.email=test@invalid',
                        'commit', '-q', '--allow-empty', '-m', 'fixture'], env=self.env, check=True)
        return primary

    def test_resize_between_gui_and_server_observations(self):
        primary = self.primary_checkout()
        self.start_gui()
        self.open_checkout(primary)
        gui = self.project_tab('main')
        initial_server = wait_for('server layout before resize', lambda: checkout_roles(self.list_panes(server=True), 'main'))
        before = self.checkout_processes(gui, primary, server=initial_server)
        _, shell, editor = initial_server
        initial_rows = {editor['top_row'], gui[2]['top_row']}
        self.cli('activate-pane', '--pane-id', str(shell['pane_id']), server=True)
        self.cli('adjust-pane-size', '--pane-id', str(shell['pane_id']), 'Down', server=True)

        def moved_layout():
            server = checkout_roles(self.list_panes(server=True), 'main')
            if server and server[2]['top_row'] not in initial_rows:
                return server

        resized = wait_for('server divider differs from both pre-resize positions', moved_layout)
        self.assertEqual(self.checkout_processes(gui, primary, server=resized), before)

    def test_server_layout_without_visible_switch_fails(self):
        primary = self.primary_checkout()
        self.start_gui()
        self.open_checkout(primary, capture_output=True)
        self.assertIsNotNone(checkout_roles(self.list_panes(server=True), 'main'))
        with self.assertRaises(ReadinessTimeout):
            self.project_tab('main', seconds=1)
        with self.checkout_step('Verify the GUI stayed in its original workspace'):
            self.assertEqual(self.gui_client().get('workspace'), 'default')

    def leave_stale_socket(self):
        self.assertFalse(self.server_socket.exists())
        with socket.socket(socket.AF_UNIX) as stale:
            stale.bind(str(self.server_socket))
        self.assertTrue(self.server_socket.is_socket())

    def test_open_recovers_stale_server_socket(self):
        primary = self.primary_checkout()
        self.start_gui()
        self.leave_stale_socket()
        self.open_checkout(primary)
        self.checkout_processes(self.project_tab('main'), primary)

    def test_gui_local_reuse_does_not_restart_stale_mux(self):
        primary = self.primary_checkout()
        self.start_gui()
        local = int(self.cli('spawn', '--domain-name', 'local', '--new-window', '--workspace', 'example',
                             '--cwd', str(primary)))
        self.leave_stale_socket()
        self.open_checkout(primary)
        self.wait_workspace('example')
        self.assertEqual(self.gui_client().get('focused_pane_id'), local)
        with socket.socket(socket.AF_UNIX) as probe:
            self.assertEqual(probe.connect_ex(str(self.server_socket)), errno.ECONNREFUSED)

    def test_failed_checkout_command_reports_exit_status(self):
        primary = self.primary_checkout()
        subprocess.run(['git', '-C', str(primary), 'config', 'wt.project', 'Bernstein'], env=self.env, check=True)
        self.start_gui()
        with self.assertRaisesRegex(AssertionError, 'bernstein open exited with status 1'):
            self.open_checkout(primary)
        self.assertFalse(self.server_socket.exists())

    def test_human_follow_up_batched_before_assignment(self):
        check_queued_follow_ups(self, 'all')

    def test_human_follow_up_answered_before_assignment(self):
        check_queued_follow_ups(self, 'one-at-a-time')

    def test_human_follow_up_batched_after_assignment(self):
        check_queued_follow_ups(self, 'all', assignment_first=True)

    def test_assignment_answer_preserved_before_separate_human_follow_up(self):
        check_queued_follow_ups(self, 'one-at-a-time', assignment_first=True)

    def test_assignment_roundtrip(self):
        check_assignment(self)

    def test_assignment_with_scratch_shell(self):
        check_assignment(self, scratch_shell=True)

    def test_assignment_after_left_split(self):
        check_assignment_after_left_split(self)

    def test_assignment_with_shell_at_same_root(self):
        check_assignment(self, duplicate_shell=True)

    def test_assignment_while_worker_is_busy(self):
        check_assignment(self, busy=True)

    def test_interrupt_does_not_release_outstanding_assignment(self):
        check_interrupted_assignment(self)

    def test_choose_checkout_before_assignment(self):
        check_assignment(self, ambiguous=True)

    def test_prompt_open_ambiguous_choice_and_cancel(self):
        check_prompt_open_choice(self)

    def test_reopen_rearranged_worker(self):
        check_reopen_rearranged_worker(self)

    def test_alias_replay_does_not_create_another_worktree(self):
        check_alias_replay(self)

    def test_retry_leaves_existing_unbound_task_unbound(self):
        check_retry_first_binding(self)

    def test_stale_selection_at_worker_startup(self):
        check_stale_startup(self)

    def test_background_reply_loss_does_not_replay_as_visible_work(self):
        check_cross_route_replay(self)

    def test_dispatch_replay(self):
        check_dispatch_replay(self)

    def test_unconfirmed_pi_does_not_receive_work(self):
        check_unconfirmed_assignment(self)

    def test_ordinary_open_with_deleted_pi_file(self):
        check_missing_file_navigation(self)

    def test_named_assignment_and_resume_from_primary_path(self):
        check_named_task_by_path(self)

    def test_resume_saved_checkout_pi(self):
        check_resume(self)

    def test_explicit_linked_checkout_receives_work(self):
        check_explicit_linked(self)

    def test_reserved_project_cannot_create_a_task(self):
        check_reserved_project(self)

    def test_open_with_work(self):
        check_open_with_work(self)

    def test_related_worktree_choice(self):
        check_open_with_work(self, related=True)

    def test_new_instead_of_related_worktree(self):
        check_open_with_work(self, related=True, choose_new=True)

    def test_prompt_open_prefers_permanent_clone(self):
        check_prompt_open(self)

    def test_coordinator_shortcut(self):
        check_jump(self)

    def test_navigation_after_editor_exits_without_cleanup(self):
        check_unclean_editor_exit(self)

    def test_editor_navigation_shortcuts(self):
        check_editor_navigation(self)

    def test_picker_marks_a_working_pi(self):
        check_picker_activity(self)

    def test_picker_returns_to_existing_checkout_tab(self):
        check_tab_picker(self)

    def test_project_checkouts(self):
        primary = self.primary_checkout()
        linked = self.root / 'linked checkout'
        subprocess.run(['git', '-C', str(primary), 'worktree', 'add', '-q', '-b', 'hh/feature', str(linked)],
                       env=self.env, check=True)
        self.start_gui()
        self.open_checkout(primary)
        panes = self.project_tab('main')
        first = self.checkout_processes(panes, primary)
        self.open_checkout(linked, panes[1]['pane_id'])
        second = self.project_tab('feature')
        self.checkout_processes(second, linked)
        self.assertEqual(panes[0]['window_id'], second[0]['window_id'])
        self.assertNotEqual(panes[0]['tab_id'], second[0]['tab_id'])
        self.open_checkout(primary, second[1]['pane_id'])
        self.assertEqual(self.checkout_processes(self.project_tab('main'), primary), first)
        self.assertEqual(len([p for p in self.list_panes(server=True) if p['workspace'] == 'example']), 6)

    def test_open_preserves_shell_only_tab(self):
        self.check_shell_tab(server=True)

    def test_open_returns_to_gui_local_shell(self):
        self.check_shell_tab(server=False)

    def check_shell_tab(self, server):
        checkout = self.root / 'example'
        subprocess.run(['git', 'init', '-q', '-b', 'main', str(checkout)], env=self.env, check=True)
        subprocess.run(['git', '-C', str(checkout), '-c', 'user.name=Fixture', '-c', 'user.email=test@invalid',
                        'commit', '-q', '--allow-empty', '-m', 'fixture'], env=self.env, check=True)
        self.start_gui()
        self.type_command('bernstein')
        self.wait_workspace('Bernstein')
        domain = [] if server else ['--domain-name', 'local']
        shell = self.cli('spawn', *domain, '--new-window', '--workspace', 'example', '--cwd', str(checkout),
                         server=server).strip()
        self.cli('set-tab-title', '--pane-id', shell, '--', 'my shell', server=server)
        def shell_tab():
            pane, = [p for p in self.list_panes(server=server) if p['workspace'] == 'example']
            return pane['tab_title'], pane['tab_id'], pane['pane_id'], self.process_id(pane, 'bash')
        before = shell_tab()
        self.action('default')
        self.wait_workspace('default')
        self.open_checkout(checkout)
        self.wait_workspace('example')
        self.assertEqual(shell_tab(), before)
        if not server:
            # The coordinator shell inherits the server socket, not this GUI's socket.
            self.action('default')
            self.wait_workspace('default')
            self.type_command('bernstein')
            self.wait_workspace('Bernstein')
            _, right = self.gui_layout()
            self.open_checkout(checkout, right['pane_id'])
            self.wait_workspace('example')
            self.assertEqual(shell_tab(), before)

    def test_attach_to_populated_mux(self):
        check_busy_attach(self)

    def test_launcher_lifecycle(self):
        extensions = Path(self.env['PI_CODING_AGENT_DIR']) / 'extensions'
        extensions.mkdir(parents=True)
        (extensions / 'ready.ts').symlink_to(FIXTURES / 'ready.ts')
        self.start_gui()
        self.assertFalse(self.server_socket.exists(), 'normal startup started a server')
        self.type_command('bernstein')  # Cold launch from a fresh shell without startup files.
        self.wait_workspace('Bernstein')
        first = self.identity()
        left, _ = self.gui_layout()
        wait_for('coordinator session_start', (self.root / 'pi-ready').exists)
        pane = str(left['pane_id'])
        self.cli('send-text', '--no-paste', '--pane-id', pane, '--', MARKER_COMMAND)
        wait_for('marker command visible in Pi editor', lambda: marker_input_visible(
            self.cli('get-text', '--pane-id', pane)), retry_cli_errors=False)
        self.cli('send-text', '--no-paste', '--pane-id', pane, '--', '\r')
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
