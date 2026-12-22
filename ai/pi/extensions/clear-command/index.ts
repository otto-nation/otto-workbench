/** `clear-command`: `/otto-clear` starts a new session (see ./wire.ts). */

import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { wire } from "./wire.ts";

export default function (pi: ExtensionAPI) {
  wire(pi);
}
