"""Exercise the live test's GUI observations with deterministic WezTerm replies."""
import json
import subprocess
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, call, patch

import reconnect


def listing(left=79, right=78, shell_rows=10, editor_rows=29):
    return [dict(workspace='example', tab_title='main', tab_id=1, pane_id=pane_id,
                 left_col=x, top_row=y, size=dict(cols=cols, rows=rows))
            for pane_id, x, y, cols, rows in ((3, 0, 0, left, shell_rows + editor_rows + 1),
                                              (4, left + 1, 0, right, shell_rows),
                                              (5, left + 1, shell_rows + 1, right, editor_rows))]


class CheckoutViewTest(unittest.TestCase):
    def setUp(self):
        self.session = reconnect.ReconnectTest('test_project_checkouts')
        self.session.app = SimpleNamespace(pid=42)
        self.session.last_gui = {}
        self.session.server_socket = Mock()
        self.session.server_socket.is_socket.return_value = True
        self.focus = json.dumps([dict(pid=42, workspace='example', focused_pane_id=3)])

    def test_ready_checkout_reported_after_the_deadline_is_rejected(self):
        with patch.object(reconnect.time, 'monotonic', return_value=0) as clock:
            def query(command, *args, server=False):
                if command == 'list-clients':
                    clock.return_value = 1.2
                    return self.focus
                return json.dumps(listing())

            self.session.cli = query
            with self.assertRaises(reconnect.ReadinessTimeout):
                self.session.project_tab('main', seconds=1)

    def test_waits_for_both_visible_proportions_after_resize(self):
        ready = listing()
        self.session.cli = Mock(side_effect=[json.dumps(listing(left=150)), self.focus,
                                             json.dumps(listing(shell_rows=21, editor_rows=18)), self.focus,
                                             json.dumps(ready), self.focus])
        self.assertEqual(self.session.project_tab('main'), ready)

    def test_identity_check_uses_the_listing_that_showed_the_resize(self):
        gui = listing()
        initial_server = listing(shell_rows=11, editor_rows=28)
        moved = listing(shell_rows=12, editor_rows=27)
        self.session.primary_checkout = Mock(return_value='/checkout')
        self.session.start_gui = Mock()
        self.session.open_checkout = Mock()
        self.session.project_tab = Mock(return_value=gui)
        self.session.list_panes = Mock(side_effect=[initial_server, AssertionError('unexpected second pre-resize listing')])

        def resize(command, *args, server=False):
            if command == 'adjust-pane-size':
                self.session.list_panes.side_effect = [initial_server, gui, moved, initial_server]

        self.session.cli = resize
        self.session.process_id = Mock(side_effect=lambda pane, program: pane['pane_id'] + 100)
        with patch.object(subprocess, 'check_output', return_value='n/checkout\n'):
            self.session.test_resize_between_gui_and_server_observations()
        checked_editors = [pane for (pane, program), _ in self.session.process_id.call_args_list if program == 'nvim']
        self.assertEqual(checked_editors, [initial_server[2], moved[2]])

    def test_no_switch_control_does_not_pass_on_cached_gui_state(self):
        self.session.primary_checkout = Mock()
        self.session.start_gui = Mock()
        self.session.open_checkout = Mock()
        self.session.last_gui = {'client': ('default', 0)}
        stalled = subprocess.TimeoutExpired(['wezterm', 'cli', 'list'], timeout=5)
        for diagnostic in (json.dumps(listing()), OSError('server socket closed')):
            with self.subTest(diagnostic_available=isinstance(diagnostic, str)):
                self.session.cli = Mock(side_effect=[json.dumps(listing()), stalled, diagnostic])
                with self.assertRaisesRegex(AssertionError, 'timed out after 5 seconds') as failure:
                    self.session.test_server_layout_without_visible_switch_fails()
                self.assertIs(failure.exception.__cause__, stalled)

    def test_no_switch_control_rejects_a_fresh_workspace_change_after_expiry(self):
        self.session.primary_checkout = Mock()
        self.session.start_gui = Mock()
        self.session.open_checkout = Mock()
        self.session.last_gui = {'client': ('default', 0)}
        observations = Mock()
        observations.project_tab.side_effect = reconnect.ReadinessTimeout('checkout not visible')
        observations.cli.return_value = self.focus
        self.session.project_tab = observations.project_tab
        self.session.list_panes = Mock(return_value=listing())
        self.session.cli = observations.cli

        with self.assertRaises(AssertionError) as failure:
            self.session.test_server_layout_without_visible_switch_fails()

        self.assertEqual(observations.mock_calls, [call.project_tab('main', seconds=1),
                                                  call.cli('list-clients', '--format', 'json')])
        self.assertIn("'example' != 'default'", str(failure.exception.__cause__))

    def test_final_workspace_query_timeout_after_readiness_expires(self):
        self.session.primary_checkout = Mock()
        self.session.start_gui = Mock()
        self.session.open_checkout = Mock()
        self.session.last_gui = {'client': ('default', 0)}
        self.session.project_tab = Mock(side_effect=reconnect.ReadinessTimeout('checkout not visible'))
        self.session.list_panes = Mock(side_effect=[listing(), OSError('server socket closed')])
        timeout = subprocess.TimeoutExpired(['wezterm', 'cli', 'list-clients'], timeout=5)
        self.session.cli = Mock(side_effect=timeout)

        with self.assertRaises(AssertionError) as failure:
            self.session.test_server_layout_without_visible_switch_fails()

        self.session.project_tab.assert_called_once()
        self.session.cli.assert_called_once_with('list-clients', '--format', 'json')
        self.assertIs(failure.exception.__cause__, timeout)
        self.assertIn('Server snapshot: server socket closed', str(failure.exception))

    def test_unresponsive_gui_fails_without_retry_or_server_fallback(self):
        not_focused = json.dumps([dict(pid=42, workspace='default', focused_pane_id=0)])
        stalled = subprocess.TimeoutExpired(['wezterm', 'cli', 'list'], timeout=5)
        self.session.cli = Mock(side_effect=[json.dumps([]), not_focused, stalled, json.dumps(listing())])
        with self.assertRaises(AssertionError) as failure:
            self.session.project_tab('main')
        self.assertIn('timed out after 5 seconds', str(failure.exception))
        self.assertIn('default', str(failure.exception))
        self.assertIn('example/main', str(failure.exception))
        self.assertEqual([call.kwargs.get('server', False) for call in self.session.cli.call_args_list],
                         [False, False, False, True])
