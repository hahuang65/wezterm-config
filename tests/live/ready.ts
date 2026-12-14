import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { writeFileSync } from "node:fs";
import { join } from "node:path";

export default function (pi: ExtensionAPI) {
  pi.on("session_start", () => {
    writeFileSync(join(process.env.BERNSTEIN_TEST_DIR!, "pi-ready"), "1");
  });
}
