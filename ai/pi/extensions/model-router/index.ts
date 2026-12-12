/**
 * `workbench/auto`: a virtual model routing each request to one of the
 * workbench's model tiers — `models.session: auto` in config.yml selects it.
 * Handlers live in ./wire.ts so tests load them under plain `node`.
 */

import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { wire } from "./wire.ts";

export default function (pi: ExtensionAPI) {
  wire(pi);
}
