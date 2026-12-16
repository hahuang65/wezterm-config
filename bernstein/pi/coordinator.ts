import type { ExtensionAPI } from '@earendil-works/pi-coding-agent';
import { publishActivity } from './activity.ts';
import { maxBytes, socketPath } from './socket.ts';
import { request } from 'node:http';
import { connect } from 'node:net';
import { isAbsolute } from 'node:path';
import { Type } from 'typebox';

function launcher(): string {
  const path = process.env.BERNSTEIN_EXECUTABLE;
  if (!path || !isAbsolute(path)) throw new Error('Start this coordinator with the built Bernstein executable.');
  return path;
}

function noListener(error: NodeJS.ErrnoException) {
  return error.code === 'ENOENT' || error.code === 'ECONNREFUSED';
}

async function workerPane(root: string, candidates: number[], signal?: AbortSignal) {
  if (!candidates.length) throw new Error(`No Bernstein worker in ${root}`);
  if (candidates.length === 1) return candidates[0];
  // Probe the private pane socket without sending an assignment or reading terminal output.
  for (const pane of candidates.reverse()) {
    const listening = await new Promise<boolean>((resolve, reject) => {
      const socket = connect({ path: socketPath(pane), signal }, () => {
        socket.end();
        resolve(true);
      });
      socket.on('error', (error: NodeJS.ErrnoException) => noListener(error) ? resolve(false) : reject(error));
    });
    if (listening) return pane;
  }
  throw new Error(`No live Bernstein worker in ${root}`);
}

// Escape ends the visible wait, not the private request that owns the assignment slot.
async function waitForReply<T>(delivery: Promise<T>, signal?: AbortSignal): Promise<T> {
  if (!signal) return delivery;
  let stop!: () => void;
  const interrupted = new Promise<never>((_, reject) => {
    stop = () => reject(new Error('Stopped waiting for the assignment'));
    if (signal.aborted) stop();
    else signal.addEventListener('abort', stop, { once: true });
  });
  try {
    return await Promise.race([delivery, interrupted]);
  } finally {
    signal.removeEventListener('abort', stop);
  }
}

function askWorker(pane: number, root: string, assignment: string) {
  const body = JSON.stringify({ root, assignment });
  if (Buffer.byteLength(body) > maxBytes) throw new Error('Assignment too large');
  return new Promise<string>((resolve, reject) => {
    const req = request({ socketPath: socketPath(pane), path: '/assign', method: 'POST', agent: false }, res => {
      const chunks: Buffer[] = [];
      let size = 0;
      res.on('data', chunk => {
        size += chunk.length;
        if (size > maxBytes) req.destroy(new Error('Assignment reply too large'));
        else chunks.push(chunk);
      });
      res.on('error', reject);
      res.on('end', () => {
        const text = Buffer.concat(chunks).toString('utf8');
        if (res.statusCode === 200) resolve(text);
        else reject(new Error(text || 'Checkout did not return an assignment reply'));
      });
    });
    req.on('error', (error: NodeJS.ErrnoException) => {
      if (noListener(error)) reject(new Error(`No live Bernstein worker in ${root}`));
      else reject(error);
    });
    req.end(body);
  });
}

function registerOpen(pi: ExtensionAPI) {
  pi.registerTool({
    name: 'bernstein_open', label: 'Open checkout', exposure: 'model-only',
    description: 'Open or focus an existing Git checkout in the visible WezTerm GUI. Accept a project name or an explicit checkout path.',
    promptSnippet: 'Open an existing local project by name or checkout path',
    promptGuidelines: ['Use bernstein_open for an explicit request to open a project. Pass the requested name or path. Do not retry a canceled choice or use this tool for background assignments.'],
    parameters: Type.Object({ project: Type.String({ minLength: 1 }) }),
    async execute(_id, { project }, signal, _onUpdate, ctx) {
      if (ctx.mode !== 'tui' || !process.stdout.isTTY) throw new Error('Opening a project needs an interactive Bernstein pane');
      const run = async (args: string[]) => {
        const result = await pi.exec(launcher(), args, { signal, timeout: 15000, maxBuffer: 1024 * 1024 });
        if (result.code !== 0 || result.truncated) throw new Error(result.stderr || 'Bernstein command failed');
        return result.stdout;
      };
      const { checkouts: rows, warnings }: { checkouts: {path: string; branch: string; project: string}[]; warnings: string[] } =
        JSON.parse(await run(['checkouts', project]));
      const warning = warnings.length ? `Search incomplete:\n${warnings.join('\n')}` : '';
      if (!rows.length) {
        throw new Error(`${warning || `No matching Git checkout for ${project}.`}\nTry an explicit path.`);
      }
      let row = rows[0];
      if (rows.length > 1 || warning) {
        const labels = rows.map(({ path, branch }) => `${branch || 'detached'} — ${path}`);
        const selected = await ctx.ui.select([warning, 'Which checkout should Bernstein open?'].filter(Boolean).join('\n'), labels, { signal });
        if (selected === undefined) throw new Error('No checkout opened');
        row = rows[labels.indexOf(selected)];
      }
      if (signal?.aborted) throw new Error('No checkout opened');
      const focus = await run(['open-choice', row.path, row.branch, row.project]);
      // The CLI normally writes to a pane. Relay only its workspace request, never arbitrary output.
      if (!/^\x1b\]1337;SetUserVar=bernstein_(?:visible_)?project=[A-Za-z0-9+/]+=*\x07$/.test(focus)) {
        throw new Error('Checkout opened but no valid workspace switch was returned');
      }
      process.stdout.write(focus);
      return { content: [{ type: 'text', text: `Opened ${row.path} (${row.branch || 'detached'})` }], details: row };
    },
  });
}

export default function (pi: ExtensionAPI) {
  publishActivity(pi);
  registerOpen(pi);
  let waiting = false;
  pi.registerTool({
    name: 'bernstein_assign', label: 'Assign to checkout Pi', exposure: 'model-only',
    description: 'Send one labeled assignment to an already-open Pi in the named WT project and wait for its ordinary reply. Does not open or focus a tab.',
    promptSnippet: 'Delegate work to the interactive checkout Pi without changing tabs',
    promptGuidelines: ['Use bernstein_assign when asked to have a checkout do work. Show the checkout label with its reply. Do not resend an interrupted assignment automatically.'],
    parameters: Type.Object({ project: Type.String({ minLength: 1 }), assignment: Type.String({ minLength: 1 }) }),
    async execute(_id, { project, assignment }, signal, _onUpdate, ctx) {
      if (waiting) throw new Error('Bernstein already has an outstanding assignment');
      waiting = true;
      let delivery: Promise<string> | undefined;
      try {
        const result = await pi.exec(launcher(), ['targets', project], { signal, timeout: 5000, maxBuffer: 1024 * 1024 });
        if (result.code || result.truncated) throw new Error(result.stderr || 'Could not list open checkouts');
        const targets: Record<string, number[]> = JSON.parse(result.stdout);
        const roots = Object.keys(targets);
        if (!roots.length) throw new Error(`No open checkout for ${project}`);
        const root = roots.length === 1 ? roots[0] : await ctx.ui.select(`Which ${project} checkout?`, roots, { signal });
        if (!root || signal?.aborted) throw new Error('No assignment sent');
        const pane = await workerPane(root, targets[root], signal);
        if (signal?.aborted) throw new Error('No assignment sent');
        delivery = askWorker(pane, root, assignment).finally(() => { waiting = false; });
        const reply = await waitForReply(delivery, signal);
        return { content: [{ type: 'text', text: `${project} (${root}): ${reply}` }], details: { project, root } };
      } finally {
        if (!delivery) waiting = false;
      }
    },
  });
}
