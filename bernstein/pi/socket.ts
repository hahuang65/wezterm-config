import { statSync } from 'node:fs';
import { dirname, join } from 'node:path';

export function socketPath(pane: number) {
  const socket = process.env.WEZTERM_UNIX_SOCKET;
  if (!socket || !Number.isSafeInteger(pane) || pane < 0) throw new Error('Missing WezTerm pane identity');
  const dir = dirname(socket);
  const stat = statSync(dir);
  if (stat.uid !== process.getuid!() || (stat.mode & 0o077)) throw new Error('Expected a private WezTerm socket directory');
  const path = join(dir, `bs-${pane}.sock`);
  if (Buffer.byteLength(path) >= 104) throw new Error('WezTerm socket directory path is too long');
  return path;
}

export const maxBytes = 48 * 1024;
