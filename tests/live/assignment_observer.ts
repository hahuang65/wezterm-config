import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { appendFileSync } from "node:fs";
import { join } from "node:path";

export default function (pi: ExtensionAPI) {
  const file = join(process.env.BERNSTEIN_TEST_DIR!, `events-${process.env.WEZTERM_PANE}`);
  const record = (id: string, value: unknown) => appendFileSync(file, JSON.stringify({ id, value }) + "\n");
  pi.on("session_start", (_event, ctx) => record(ctx.sessionManager.getSessionId(), "ready"));
  pi.on("agent_settled", (event, ctx) => record(ctx.sessionManager.getSessionId(), event.aborted ? "aborted" : "settled"));
  pi.on("message_end", ({ message }, ctx) => {
    if (message.role === "assistant" || message.role === "custom") {
      record(ctx.sessionManager.getSessionId(), message);
    }
  });
}
