"""An explicit WT resume must not turn into a fresh session or run in a different checkout."""
import json
import os
from pathlib import Path
import shutil
import socket
from socketserver import UnixStreamServer
from http.server import BaseHTTPRequestHandler
from threading import Thread
from urllib.parse import parse_qs, urlsplit
import subprocess
import tempfile
import unittest

from build_binary import build_binary
from resume_case import managed_atlas


@unittest.skipUnless(shutil.which('wt') and shutil.which('git'), 'requires WT and Git')
class ResumeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.binary = build_binary()

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name).resolve()
        tools = self.home / 'bin'
        tools.mkdir()
        self.cli = tools / 'wezterm'
        self.env = {'HOME': str(self.home), 'PATH': f"{tools}:{os.environ['PATH']}", 'WEZTERM_PANE': '1'}
        self.checkout = managed_atlas(self.env)
        self.saved = self.home / 'saved.jsonl'
        self.calls = self.home / 'calls'
        self.branch = subprocess.check_output(['git', 'branch', '--show-current'], cwd=self.checkout, env=self.env, text=True).strip()

    def bind(self):
        subprocess.run(['wt', 'session', 'bind', 'draft', '--harness', 'pi', '--conversation', str(self.saved)],
                       cwd=self.checkout, env=self.env, check=True, stdout=subprocess.DEVNULL)

    def resume(self):
        return subprocess.run([self.binary, 'resume-choice', self.checkout, self.branch, 'Atlas', 'draft'],
                              env=self.env, capture_output=True, text=True, timeout=10)

    def test_no_saved_conversation_does_not_start_mux(self):
        self.cli.symlink_to(Path(__file__).resolve().parents[1] / 'fixtures/wezterm')
        self.env.update(calls=str(self.calls), listing='[]')
        result = self.resume()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('No WT-saved Pi conversation', result.stderr)
        self.assertFalse(self.calls.exists())

    def test_open_reuses_tab_with_missing_saved_file_but_resume_refuses(self):
        self.saved.touch()
        self.bind()
        self.saved.unlink()
        self.cli.symlink_to(Path(__file__).resolve().parents[1] / 'fixtures/wezterm')
        listing = [{'workspace': 'Atlas', 'window_id': 1, 'pane_id': 42, 'left_col': 0, 'cwd': self.checkout.as_uri()}]
        self.env.update(calls=str(self.calls), listing=json.dumps(listing))
        result = subprocess.run([self.binary, 'open-choice', self.checkout, self.branch, 'Atlas', 'draft'],
                                env=self.env, capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('SetUserVar=bernstein_project=', result.stdout)
        calls = self.calls.read_text().splitlines()
        self.assertEqual(calls, ['list --format json', 'activate-pane --pane-id 42'])
        resume = self.resume()
        self.assertNotEqual(resume.returncode, 0)
        self.assertIn('Cannot resume saved Pi conversation', resume.stderr)
        self.assertEqual(self.calls.read_text().splitlines(), calls)

    def test_plain_open_without_a_tab_or_bound_file_opens_only_shell_and_editor(self):
        self.saved.touch()
        self.bind()
        self.saved.unlink()
        self.cli.symlink_to(Path(__file__).resolve().parents[1] / 'fixtures/wezterm')
        self.env.update(calls=str(self.calls), listing='[]')
        args = [self.checkout, self.branch, 'Atlas', 'draft']
        def open_as(mode):
            return subprocess.run([self.binary, mode, *args], env=self.env, capture_output=True, text=True, timeout=10)
        result = open_as('open-choice')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('SetUserVar=bernstein_project=', result.stdout)
        self.assertIn('saved Pi conversation file is missing', result.stderr)
        calls = self.calls.read_text()
        self.assertIn(f'spawn --new-window --workspace Atlas --cwd {self.checkout}', calls)
        self.assertIn(f'--cwd {self.checkout} -- nvim', calls)
        self.assertNotIn(' pi ', calls)
        for mode in ('resume-choice', 'work-choice'):
            strict = open_as(mode)
            self.assertNotEqual(strict.returncode, 0)
            self.assertEqual(strict.stdout, '')
            self.assertEqual(self.calls.read_text(), calls)
        binding = subprocess.check_output(['wt', 'session', 'inspect', 'draft', '--harness', 'pi'], cwd=self.checkout, env=self.env)
        self.assertEqual(json.loads(binding)['conversation'], str(self.saved))
        self.assertFalse(self.saved.exists())

    def test_duplicate_session_id_refuses_cold_start_before_pi_split(self):
        self.saved.write_text(json.dumps({'type': 'session', 'id': 'fixture', 'cwd': str(self.checkout)}) + '\n')
        backup = self.home / 'backup.jsonl'
        backup.write_bytes(self.saved.read_bytes())
        self.bind()
        self.cli.symlink_to(Path(__file__).resolve().parents[1] / 'fixtures/wezterm')
        self.env.update(calls=str(self.calls), listing='[]')
        for mode in ('open-choice', 'work-choice', 'resume-choice'):
            with self.subTest(mode=mode):
                result = subprocess.run([self.binary, mode, self.checkout, self.branch, 'Atlas', 'draft'],
                                        env=self.env, capture_output=True, text=True, timeout=10)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn('ambiguous', result.stderr)
                self.assertEqual(result.stdout, '')
                self.assertEqual(set(self.calls.read_text().splitlines()), {'list --format json'})

    def prepare_identity_probe(self):
        self.saved.write_text(json.dumps({'type': 'session', 'id': 'fixture', 'cwd': str(self.checkout)}) + '\n')
        self.bind()
        mux = self.home / 'sock'
        mux.touch()
        self.env['WEZTERM_UNIX_SOCKET'] = str(mux)
        self.cli.write_text('#!/bin/sh\nset -eu\necho "$*" >> "$HOME/calls"\n'
                            'case "$*" in *"list --format json") echo "$listing";; *"list-clients --format json") echo "[]";; '
                            '*" spawn "*) echo 5;; *" -- nvim") echo 6;; *" split-pane "*) echo 7;; esac\n')
        self.cli.chmod(0o700)
        rows = [{'workspace': 'Atlas', 'window_id': 1, 'pane_id': n, 'left_col': 0,
                 'cwd': self.checkout.as_uri()} for n in (42, 43)]
        self.env['listing'] = json.dumps(rows)
        expected = {'root': [str(self.checkout)], 'file': [str(self.saved)], 'id': ['fixture']}

        class Worker(BaseHTTPRequestHandler):
            def do_HEAD(self):
                url = urlsplit(self.path)
                self.send_response(204 if url.path == '/session-identity' and parse_qs(url.query) == expected else 409)
                self.end_headers()

            protocol_version = 'HTTP/1.1'

            def log_message(self, *_args):
                pass

        return rows, Worker

    def test_cold_open_requires_confirmation_from_new_saved_worker(self):
        _, Worker = self.prepare_identity_probe()
        self.env['listing'] = '[]'
        requests = []

        class WrongFile(Worker):
            def do_HEAD(self):
                requests.append(parse_qs(urlsplit(self.path).query))
                self.send_response(409)
                self.end_headers()

        with UnixStreamServer(str(self.home / 'bs-7.sock'), WrongFile) as live:
            thread = Thread(target=live.serve_forever)
            thread.start()
            try:
                result = subprocess.run([self.binary, 'open-choice', self.checkout, self.branch, 'Atlas', 'draft'],
                                        env=self.env, capture_output=True, text=True, timeout=10)
            finally:
                live.shutdown()
                thread.join()
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(result.stdout, '')
        self.assertIn('did not confirm the saved Pi conversation', result.stderr)
        self.assertIn('pane 7', result.stderr)
        self.assertIn('no assignment sent', result.stderr)
        self.assertNotIn('kill-pane', self.calls.read_text())
        self.assertEqual(requests, [{'root': [str(self.checkout)], 'file': [str(self.saved)], 'id': ['fixture']}])

    def test_resume_checks_later_workers_after_an_identity_timeout(self):
        rows, Worker = self.prepare_identity_probe()
        with socket.socket(socket.AF_UNIX) as stalled, UnixStreamServer(str(self.home / 'bs-43.sock'), Worker) as live:
            stalled.bind(str(self.home / 'bs-42.sock'))
            stalled.listen()  # Connections succeed but no identity response arrives.
            thread = Thread(target=live.serve_forever)
            thread.start()
            try:
                result = self.resume()
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(json.loads(result.stdout)['pane'], 43)
                self.assertIn('activate-pane --pane-id 43', self.calls.read_text())
                self.env['listing'] = json.dumps(rows[:1])
                self.calls.unlink()
                result = self.resume()
                self.assertNotEqual(result.returncode, 0)
                self.assertIn('timed out', result.stderr)
                self.assertEqual(result.stdout, '')
                self.assertEqual(len(self.calls.read_text().splitlines()), 1, 'inventory only: no activation or new Pi')
            finally:
                live.shutdown()
                thread.join()

    def test_unsupported_identity_probe_does_not_authorize_another_pi(self):
        rows, Worker = self.prepare_identity_probe()

        class OlderWorker(Worker):
            def do_HEAD(self):
                self.send_response(self.server.status)
                self.end_headers()

        with UnixStreamServer(str(self.home / 'bs-42.sock'), OlderWorker) as old, \
                UnixStreamServer(str(self.home / 'bs-43.sock'), Worker) as live:
            threads = [Thread(target=server.serve_forever) for server in (old, live)]
            for thread in threads:
                thread.start()
            try:
                for code in (400, 404, 405):
                    with self.subTest(code=code):
                        old.status = code
                        self.env['listing'] = json.dumps(rows[:1])
                        self.calls.unlink(missing_ok=True)
                        result = self.resume()
                        self.assertEqual(len(self.calls.read_text().splitlines()), 1, 'inventory only: no duplicate startup')
                        self.assertNotEqual(result.returncode, 0)
                        self.assertIn('identity check unsupported in pane 42', result.stderr)
                        self.assertEqual(result.stdout, '')

                self.env['listing'] = json.dumps(rows)
                result = self.resume()
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(json.loads(result.stdout)['pane'], 43)
                self.assertIn('activate-pane --pane-id 43', self.calls.read_text())
            finally:
                for server, thread in zip((old, live), threads):
                    server.shutdown()
                    thread.join()

    def test_branch_changed_during_editor_setup_blocks_work_dispatch(self):
        self.cli.write_text('#!/bin/sh\nset -eu\necho "$*" >> "$HOME/calls"\ncase "$*" in\n'
                            '  *"list --format json") echo "[]";;\n'
                            '  *" -- nvim") git -C "$CHECKOUT" switch -qc other; echo 2;;\n'
                            '  *) echo 1;;\nesac\n')
        self.cli.chmod(0o700)
        result = subprocess.run([self.binary, 'work-choice', self.checkout, self.branch, 'Atlas', 'draft'],
                                env={**self.env, 'CHECKOUT': str(self.checkout)}, capture_output=True, text=True, timeout=10)
        self.assertEqual(subprocess.check_output(['git', 'branch', '--show-current'], cwd=self.checkout,
                                                 env=self.env, text=True).strip(), 'other')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('stale', result.stderr)
        self.assertEqual(result.stdout, '', 'must not return a worker pane to the coordinator')
        self.assertNotIn(' pi ', self.calls.read_text())
        self.assertNotIn('set-tab-title', self.calls.read_text())

    def test_binding_added_during_editor_setup_blocks_fresh_pi(self):
        self.saved.write_text(json.dumps({'type': 'session', 'id': 'late', 'cwd': str(self.checkout)}) + '\n')
        self.cli.write_text('#!/bin/sh\nset -eu\necho "$*" >> "$HOME/calls"\ncase "$*" in\n'
                            '  *"list --format json") echo "[]";;\n'
                            '  *" -- nvim") cd "$CHECKOUT"; wt session bind draft --harness pi '
                            '--conversation "$HOME/saved.jsonl" >/dev/null; echo 2;;\n'
                            '  *) echo 1;;\nesac\n')
        self.cli.chmod(0o700)
        result = subprocess.run([self.binary, 'work-choice', self.checkout, self.branch, 'Atlas', 'draft'],
                                env={**self.env, 'CHECKOUT': str(self.checkout)}, capture_output=True, text=True, timeout=10)
        binding = subprocess.check_output(['wt', 'session', 'inspect', 'draft', '--harness', 'pi'],
                                          cwd=self.checkout, env=self.env, text=True)
        self.assertEqual(json.loads(binding)['conversation'], str(self.saved))
        self.assertNotIn(' pi ', self.calls.read_text())
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('Saved Pi conversation changed', result.stderr)
        self.assertEqual(result.stdout, '', 'no focus signal or dispatch target after a changed binding')

    def test_saved_file_removed_while_neovim_starts_blocks_pi_split(self):
        self.saved.write_text(json.dumps({'type': 'session', 'id': 'fixture', 'cwd': str(self.checkout)}) + '\n')
        self.bind()
        self.cli.write_text('#!/bin/sh\necho "$*" >> "$HOME/calls"\ncase "$*" in\n'
                            '  *"list --format json") echo "[]";;\n'
                            '  *" -- nvim") rm "$HOME/saved.jsonl"; echo 2;;\n'
                            '  *) echo 1;;\nesac\n')
        self.cli.chmod(0o700)
        result = self.resume()
        self.assertFalse(self.saved.exists())
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('Cannot resume saved Pi conversation', result.stderr)
        self.assertNotIn(' pi ', self.calls.read_text())

    def test_disappearing_conversation_is_not_passed_to_pi(self):
        self.saved.write_text(json.dumps({'type': 'session', 'id': 'fixture', 'cwd': str(self.checkout)}) + '\n')
        self.bind()
        self.cli.write_text('#!/bin/sh\necho "$*" >> "$HOME/calls"\ncase "$*" in *"list --format json") '
                            'rm -f "$HOME/saved.jsonl"; echo "[]";; *) echo 1;; esac\n')
        self.cli.chmod(0o700)
        result = self.resume()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('Cannot resume saved Pi conversation', result.stderr)
        self.assertNotIn('spawn', self.calls.read_text())
