/**
 * Introspect load-time tool, slash-command, and CLI-flag registrations across
 * every Pi extension directory's `wire.ts` under an extensions root.
 *
 * Single owner shared by `bin/local/validate-prose-refs` (dynamic slash-command
 * discovery) and `tests/pi_extensions_install.bats` (collision-safety checks).
 *
 * Usage: node ai/pi/extensions/_shared/inspect-wire.ts <extensions-root>
 */

import fs from "node:fs";
import path from "node:path";
import { pathToFileURL } from "node:url";

export interface WireRegistrations {
  tools: string[];
  commands: string[];
  flags: string[];
}

export async function inspectExtensionsRoot(root: string): Promise<Record<string, WireRegistrations>> {
  const result: Record<string, WireRegistrations> = {};
  if (!fs.existsSync(root)) return result;

  const entries = fs
    .readdirSync(root, { withFileTypes: true })
    .sort((a, b) => a.name.localeCompare(b.name));

  for (const entry of entries) {
    if (!entry.isDirectory() || entry.name.startsWith("_")) continue;
    const wirePath = path.join(root, entry.name, "wire.ts");
    if (!fs.existsSync(wirePath)) continue;

    const mod = await import(pathToFileURL(wirePath).href);
    if (typeof mod.wire !== "function") continue;

    const recorded: WireRegistrations = { tools: [], commands: [], flags: [] };
    const stubs: Record<string, unknown> = {
      on() {},
      registerTool(def: { name?: unknown }) {
        recorded.tools.push(typeof def?.name === "string" ? def.name : "<unnamed>");
      },
      registerCommand(name: unknown) {
        recorded.commands.push(typeof name === "string" ? name : "<unnamed>");
      },
      registerFlag(name: unknown) {
        recorded.flags.push(typeof name === "string" ? name : "<unnamed>");
      },
      registerShortcut() {},
      registerProvider() {},
      registerVirtualModel() {},
      registerMessageRenderer() {},
      registerEntryRenderer() {},
      registerToolRenderer() {},
      sendMessage() {},
      appendEntry() {},
      getActiveTools() {
        return [];
      },
      getAllTools() {
        return [];
      },
      setActiveTools() {},
    };
    // Unstubbed ExtensionAPI methods become no-ops so new SDK surface never breaks validation.
    const fakePi = new Proxy(stubs, {
      get: (target, prop) => (prop in target ? target[prop as string] : () => {}),
    });

    mod.wire(fakePi, { env: {}, block: () => ({}) });
    result[entry.name] = recorded;
  }

  return result;
}

if (import.meta.url === pathToFileURL(process.argv[1] ?? "").href) {
  const root = process.argv[2];
  if (!root) {
    console.error("Usage: inspect-wire.ts <extensions-root>");
    process.exit(2);
  }
  const data = await inspectExtensionsRoot(path.resolve(root));
  process.stdout.write(`${JSON.stringify(data)}\n`);
}
