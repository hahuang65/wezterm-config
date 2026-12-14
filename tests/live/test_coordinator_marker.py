"""Check the marker input as rendered in Pi's editor, before Enter is sent."""
import unittest

from coordinator_marker import marker_input_visible


class CoordinatorMarkerTest(unittest.TestCase):
    def test_requires_the_complete_command_on_adjacent_rows(self):
        first = "!printf '%s%s\\n'"
        last = 'bernstein- reconnected'
        wrapped = first.ljust(28) + '\n' + last.ljust(28)
        self.assertTrue(marker_input_visible(wrapped))
        self.assertTrue(marker_input_visible(first + ' ' + last))
        self.assertTrue(marker_input_visible(first + '\nbernstein- recon\nnected'))
        for incomplete in (wrapped[1:], wrapped.replace('reconnected', 'reconnect'),
                           wrapped.replace('\n', '\n\n'), last, 'bernstein-reconnected'):
            with self.subTest(incomplete=incomplete):
                self.assertFalse(marker_input_visible(incomplete))
