import type { ExtensionAPI, ExtensionContext } from '@earendil-works/pi-coding-agent';

export function publishActivity(pi: ExtensionAPI) {
  function mark(ctx: ExtensionContext, working: boolean) {
    if (ctx.mode !== 'tui' || !process.stdout.isTTY) return;
    const value = working ? Buffer.from('working').toString('base64') : '';
    process.stdout.write(`\x1b]1337;SetUserVar=bernstein_activity=${value}\x07`);
  }

  pi.on('session_start', (_event, ctx) => mark(ctx, !ctx.isIdle()));
  pi.on('agent_start', (_event, ctx) => mark(ctx, true));
  pi.on('agent_settled', (_event, ctx) => mark(ctx, false));
  pi.on('session_shutdown', (_event, ctx) => mark(ctx, false));
}
