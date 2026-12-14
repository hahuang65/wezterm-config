"""Recognize the complete marker command in one GUI snapshot of Pi's editor."""

# Only the shell output contains the joined marker.
MARKER_COMMAND = "!printf '%s%s\\n' bernstein- reconnected"


def marker_input_visible(screen):
    remaining = MARKER_COMMAND
    for line in screen.splitlines():
        row = line.strip(' ')
        if row.startswith('!'):
            remaining = MARKER_COMMAND
        if not row or not remaining.startswith(row):
            remaining = MARKER_COMMAND
            continue
        # Pi may wrap between words or inside a word. Ignore only row-edge padding.
        remaining = remaining[len(row):]
        if remaining.startswith(' '):
            remaining = remaining[1:]
        if not remaining:
            return True
    return False
