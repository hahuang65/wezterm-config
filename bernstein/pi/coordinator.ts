import type { ExtensionAPI } from '@earendil-works/pi-coding-agent';
import { publishActivity } from './activity.ts';
import { maxBytes, socketPath } from './socket.ts';
import { request } from 'node:http';
import { connect } from 'node:net';
import { Type } from 'typebox';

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

export default function (pi: ExtensionAPI) {
  publishActivity(pi);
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
        const result = await pi.exec('bernstein', ['targets', project], { signal, timeout: 5000, maxBuffer: 1024 * 1024 });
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
