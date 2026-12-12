// Run Pi's built-in shell tool without calling a model or printing its output to the pane.
import { createBashTool, type ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { writeFileSync } from "node:fs";
import { join } from "node:path";

export default function (pi: ExtensionAPI) {
  pi.on("session_start", async (_event, ctx) => {
    const file = join(process.env.BERNSTEIN_TEST_DIR!, "tool-result.json");
    try {
      const result = await createBashTool(ctx.cwd).execute("launcher-test", { command: "bernstein", timeout: 10 });
      writeFileSync(file, JSON.stringify(result.content));
    } catch (error) {
      writeFileSync(file, JSON.stringify({ error: String(error) }));
    }
    ctx.shutdown();
  });
}
