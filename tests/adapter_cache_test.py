"""Exercise adapter writes through the real launcher, without starting WezTerm."""
import os
from pathlib import Path
import resource
import signal
import subprocess
import sys
import tempfile
import unittest


BINARY = Path(sys.argv.pop(1)).resolve()
TESTS = Path(__file__).resolve().parent
SOURCE = (TESTS.parent / 'bernstein/pi/coordinator.ts').read_bytes()


class AdapterCacheTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        self.env = {**os.environ, 'HOME': str(self.home), 'WEZTERM_PANE': '1',
                    'PATH': str(TESTS / 'fixtures') + os.pathsep + os.environ['PATH'],
                    'calls': str(self.home / 'calls'), 'listing': '[]'}

    def launch(self, limited=False):
        def limit_file_size():
            signal.signal(signal.SIGXFSZ, signal.SIG_IGN)
            resource.setrlimit(resource.RLIMIT_FSIZE, (1200, 1200))
        return subprocess.run([BINARY], env=self.env, capture_output=True, text=True, timeout=5,
                              preexec_fn=limit_file_size if limited else None)

    def test_retry_after_failed_first_write(self):
        failed = self.launch(limited=True)
        self.assertNotEqual(failed.returncode, 0)
        self.assertIn('File too large', failed.stderr)
        cache, = self.home.glob('.cache/bernstein/*/socket.ts')
        adapter = cache.with_name('coordinator.ts')
        self.assertFalse(adapter.exists(), 'incomplete adapter published at the final path')
        retry = self.launch()
        self.assertEqual(retry.returncode, 0, retry.stderr)
        self.assertEqual(adapter.read_bytes(), SOURCE)

    def test_repairs_partial_file_left_by_older_launcher(self):
        initial = self.launch()
        self.assertEqual(initial.returncode, 0, initial.stderr)
        adapter, = self.home.glob('.cache/bernstein/*/coordinator.ts')
        prefix = SOURCE[:900]
        adapter.write_bytes(prefix)
        failed = self.launch(limited=True)
        self.assertNotEqual(failed.returncode, 0)
        self.assertEqual(adapter.read_bytes(), prefix, 'failed repair changed the final path')
        retry = self.launch()
        self.assertEqual(retry.returncode, 0, retry.stderr)
        self.assertEqual(adapter.read_bytes(), SOURCE)
        self.assertEqual(adapter.stat().st_mode & 0o777, 0o600)


if __name__ == '__main__':
    unittest.main()
