"""Exercise the desktop prerequisite without opening or activating an application."""
from pathlib import Path
import subprocess
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import reconnect


class DesktopFocusTest(unittest.TestCase):
    def test_background_gui_cannot_send_a_checkout_command(self):
        for starts_frontmost in (False, True):
            with self.subTest(starts_frontmost=starts_frontmost):
                session = reconnect.ReconnectTest('test_project_checkouts')
                session.app = SimpleNamespace(pid=42)
                session.root = Path('/unused')
                session.last_gui = {}
                session.server_socket = Mock()
                session.server_socket.is_socket.return_value = False
                session.cli = Mock()
                session.type_command = Mock(side_effect=AssertionError('sent a checkout command'))
                with patch.object(subprocess, 'check_output', return_value='42' if starts_frontmost else '99') as front:
                    def selected():
                        front.return_value = '99'  # Another app is frontmost when WezTerm replies.
                        return {'focused_pane_id': 3}

                    session.gui_client = Mock(side_effect=selected)
                    with self.assertRaisesRegex(RuntimeError, 'test GUI.*42.*frontmost.*99'):
                        session.open_checkout(session.root, pane_id=3)
                session.type_command.assert_not_called()
                if starts_frontmost:
                    session.cli.assert_called_once_with('activate-pane', '--pane-id', '3')
                else:
                    session.cli.assert_not_called()
