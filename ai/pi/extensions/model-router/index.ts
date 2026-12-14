/**
 * `workbench/auto`: a virtual model routing each request to one of the
 * workbench's model tiers — `models.session: auto` in config.yml selects it.
 * Handlers live in ./wire.ts so tests load them under plain `node`; this file
 * supplies the Pi SDK runtime values.
 */

import { uuidv7 } from "@earendil-works/pi-ai";
import {
  BorderedLoader,
  convertToLlm,
  serializeConversation,
  type ExtensionAPI,
} from "@earendil-works/pi-coding-agent";
import { wire } from "./wire.ts";

export default function (pi: ExtensionAPI) {
  wire(pi, {
    convertToLlm: (messages) => convertToLlm(messages as never),
    serializeConversation: (messages) => serializeConversation(messages as never),
    newLoader: (tui, theme, message) => new BorderedLoader(tui as never, theme as never, message),
    uuid: uuidv7,
  });
}
