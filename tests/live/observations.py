"""Bounded observations for the disposable macOS desktop tests."""
import subprocess
import time


class ReadinessTimeout(AssertionError):
    """The probe did not observe its expected state within the polling window."""


def wait_for(description, probe, seconds=25, *, retry_cli_errors=True):
    deadline = time.monotonic() + seconds
    last = None
    while time.monotonic() < deadline:
        try:
            last = probe()
            if last:
                if time.monotonic() >= deadline:
                    break
                return last
        except subprocess.CalledProcessError as error:
            if not retry_cli_errors:
                raise
            last = error.stderr
        time.sleep(0.1)
    raise ReadinessTimeout(f'Timed out: {description} (last result: {last!r})')


def require_frontmost(gui_pid):
    # Ask AppKit about the desktop, not WezTerm about its selected pane.
    query = 'ObjC.import("AppKit"); $.NSWorkspace.sharedWorkspace.frontmostApplication.processIdentifier'
    try:
        pid = int(subprocess.check_output(['/usr/bin/osascript', '-l', 'JavaScript', '-e', query],
                                          text=True, timeout=5))
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        raise RuntimeError('Cannot verify the macOS foreground prerequisite for shell selection') from error
    if pid != gui_pid:
        raise RuntimeError(f'Shell selection requires the test GUI (PID {gui_pid}) to be frontmost; '
                           f'macOS reports PID {pid}. Leave the desktop idle for the live tests.')
