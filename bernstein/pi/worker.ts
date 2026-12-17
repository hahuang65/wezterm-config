import type { ExtensionAPI } from '@earendil-works/pi-coding-agent';
import { publishActivity } from './activity.ts';
import { maxBytes, socketPath } from './socket.ts';
import { createServer, type IncomingMessage, type ServerResponse } from 'node:http';
import { randomUUID } from 'node:crypto';
import { realpathSync } from 'node:fs';

async function assignment(req: IncomingMessage, root: string) {
  if (req.method !== 'POST' || req.url !== '/assign') throw new Error('Invalid assignment request');
  const chunks: Buffer[] = [];
  let size = 0;
  for await (const chunk of req) {
    size += chunk.length;
    if (size > maxBytes) throw new Error('Assignment too large');
    chunks.push(chunk);
  }
  const data = JSON.parse(Buffer.concat(chunks).toString('utf8'));
  if (data.root !== root) throw new Error('Checkout no longer matches the target');
  if (typeof data.assignment !== 'string' || !data.assignment.trim()) throw new Error('Empty assignment');
  return data.assignment as string;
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
    server = createServer(async (req, res) => {
      try {
        const prompt = await assignment(req, root);
        if (pending) return void res.writeHead(409).end('Checkout already has an outstanding assignment');
        const id = randomUUID();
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
