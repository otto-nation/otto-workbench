/**
 * `jobs`: background shell jobs (`job_start`, `job_list`, `job_output`,
 * `job_extend`, `job_kill`) in every interactive Pi session on this machine.
 *
 * When a repository ships its own project-local `jobs` tools, Pi loads project
 * extensions before user extensions and dispatches `session_start` in load
 * order. Because this extension registers its tools inside `session_start`
 * through `_shared/fallback-tools.ts` only when none of `job_*` is already
 * registered — and registers no slash commands and touches UI status / temp
 * dirs only after its own `job_start` runs — it avoids Pi's load-time tool
 * conflict error and stays inert beside a project-local copy.
 */

import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { wire } from "./wire.ts";

export default function (pi: ExtensionAPI) {
  wire(pi);
}
