import type { ExtensionAPI, ExtensionContext } from '@earendil-works/pi-coding-agent';
import { publishActivity } from './activity.ts';
import { maxBytes, socketPath } from './socket.ts';
import { createServer, type IncomingMessage, type ServerResponse } from 'node:http';
import { createHash, randomUUID } from 'node:crypto';
import { execFileSync } from 'node:child_process';
import { realpathSync } from 'node:fs';
import { isAbsolute } from 'node:path';

function matchesSession(ctx: ExtensionContext, file: unknown, id: unknown) {
  return typeof file === 'string' && typeof id === 'string' &&
    ctx.sessionManager.getSessionFile() === file && ctx.sessionManager.getSessionId() === id;
}

async function assignment(req: IncomingMessage, root: string, ctx: ExtensionContext, liveToken: () => string) {
  if (req.method !== 'POST' || req.url !== '/assign-checked') throw new Error('Invalid assignment request');
  const chunks: Buffer[] = [];
  let size = 0;
  for await (const chunk of req) {
    size += chunk.length;
    if (size > maxBytes) throw new Error('Assignment too large');
    chunks.push(chunk);
  }
  const data = JSON.parse(Buffer.concat(chunks).toString('utf8'));
  if (data.root !== root) throw new Error('Checkout no longer matches the target');
  if (data.token !== liveToken()) throw new Error('Pi conversation no longer matches the target');
  if (data.session != null && !matchesSession(ctx, data.session.file, data.session.id)) throw new Error('Pi conversation no longer matches the target');
  if (typeof data.assignment !== 'string' || !data.assignment.trim()) throw new Error('Empty assignment');
  if (data.bindTask !== undefined && (typeof data.bindTask !== 'string' || !/^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$/.test(data.bindTask))) {
    throw new Error('Invalid worktree task');
  }
  if (typeof data.operation !== 'string' || !/^[0-9a-f]{64}$/.test(data.operation)) {
    throw new Error('Invalid assignment operation ID');
  }
  if (data.session !== undefined || data.bindTask !== undefined) {
    const exe = process.env.BERNSTEIN_EXECUTABLE;
    if (!exe || !isAbsolute(exe) || data.session === undefined || (data.bindTask && data.bindTask !== data.task)) {
      throw new Error('Cannot verify checkout choice; no assignment sent');
    }
    const choice = { root, branch: data.branch, project: data.project, task: data.task, session: data.session };
    try {
      execFileSync(exe, ['verify-choice', JSON.stringify(choice)], { cwd: root, stdio: 'pipe', timeout: 15000 });
    } catch {
      throw new Error('Checkout or saved Pi conversation is stale or could not be verified; no assignment sent');
    }
  }
  return { prompt: data.assignment as string, bindTask: data.bindTask as string | undefined, operation: data.operation as string };
}

export default function (pi: ExtensionAPI) {
  publishActivity(pi);
  let pending: { id: string; res: ServerResponse; phase: 'queued' | 'answering' | 'answered'; overlapped?: boolean; clearStatus: () => void; reply?: string } | undefined;
  let server: ReturnType<typeof createServer> | undefined;
  function finish(status: number, text: string) {
    if (!pending) return;
    pending.clearStatus();
    pending.res.writeHead(status).end(text);
    pending = undefined;
  }
  pi.on('session_start', async (_event, ctx) => {
    if (ctx.mode !== 'tui') return;
    const root = realpathSync(ctx.cwd);
    const path = socketPath(Number(process.env.WEZTERM_PANE));
    const instance = randomUUID();
    const liveToken = () => createHash('sha256').update(JSON.stringify([
      instance, ctx.sessionManager.getSessionFile(), ctx.sessionManager.getSessionId(),
    ])).digest('hex');
    server = createServer(async (req, res) => {
      try {
        if (req.method === 'HEAD') {
          const url = new URL(req.url!, 'http://localhost');
          const file = url.searchParams.get('file'), id = url.searchParams.get('id');
          if (url.pathname !== '/session-identity' || url.searchParams.get('root') !== root ||
              ((file !== null || id !== null) && !matchesSession(ctx, file, id))) return void res.writeHead(409).end();
          return void res.writeHead(204, { 'x-bernstein-target': liveToken(),
            'x-bernstein-session': encodeURIComponent(ctx.sessionManager.getSessionId()) }).end();
        }
        const { prompt, bindTask, operation } = await assignment(req, root, ctx, liveToken);
        if (ctx.sessionManager.getEntries().some(e => e.type === 'custom' && e.customType === 'bernstein-received' && e.data === operation)) {
          return void res.writeHead(409).end('Assignment already received; not sent again');
        }
        if (pending) return void res.writeHead(409).end('Checkout already has an outstanding assignment');
        if (bindTask) {
          const file = ctx.sessionManager.getSessionFile();
          if (!file) throw new Error('New worktree requires a persistent Pi conversation');
          // WT verifies this process is at the task root and refuses to replace an existing binding.
          execFileSync('wt', ['session', 'bind', bindTask, '--harness', 'pi', '--conversation', file],
            { cwd: root, stdio: 'pipe', timeout: 5000 });
        }
        const id = operation;
        pi.appendEntry('bernstein-received', id);
        pending = { res, id, phase: 'queued', clearStatus: () => ctx.ui.setStatus('bernstein', undefined) };
        if (!ctx.isIdle()) ctx.ui.setStatus('bernstein', 'Bernstein follow-up queued');
        pi.sendMessage({ customType: 'bernstein-assignment', details: { id },
          content: `Assignment from Bernstein:\n${prompt}`, display: true }, { deliverAs: 'followUp', triggerTurn: true });
      } catch (error) {
        if (pending?.res === res) return finish(400, String(error));
        res.writeHead(400).end(String(error));
      }
    });
    await new Promise<void>((resolve, reject) => server!.once('error', reject).listen(path, resolve));
  });
  // Pi can deliver several queued inputs in one turn, in either order.
  let humanInputThisTurn = false;
  pi.on('turn_start', () => { humanInputThisTurn = false; });
  pi.on('message_end', ({ message }) => {
    if (message.role === 'user') humanInputThisTurn = true;
    if (!pending) return;
    if (message.role === 'custom' && message.customType === 'bernstein-assignment' && (message.details as { id?: string } | undefined)?.id === pending.id) {
      pending.clearStatus();
      pending.phase = 'answering';
      pending.overlapped = humanInputThisTurn;
    } else if (pending.phase === 'answering' && message.role === 'user') {
      // A new prompt after an ordinary stop has its own answer. Keep the assignment's reply until settlement.
      if (pending.reply !== undefined) pending.phase = 'answered';
      else pending.overlapped = true;
    } else if (pending.phase === 'answering' && message.role === 'assistant') {
      pending.reply = message.stopReason === 'stop' ? message.content.filter(p => p.type === 'text').map(p => p.text).join('\n') : undefined;
    }
  });
  pi.on('agent_settled', ({ aborted }) => {
    if (!pending) return;
    if (pending.overlapped) finish(409, 'Human input overlapped the assignment; no unambiguous reply');
    else if (!pending.reply || (aborted && pending.phase !== 'answered')) finish(409, 'Pi settled without an ordinary assignment reply');
    else if (Buffer.byteLength(pending.reply) > maxBytes) finish(413, 'Assignment reply too large');
    else finish(200, pending.reply);
  });
  pi.on('session_shutdown', () => {
    finish(409, 'Checkout session ended before replying');
    server?.close();
    server?.closeAllConnections();
  });
}
