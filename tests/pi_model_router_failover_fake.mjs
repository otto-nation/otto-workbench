// A stand-in for the parts of pi's ExtensionAPI and ExtensionContext that
// ai/pi/extensions/model-router/wire.ts uses, with tiers and backups injected
// as `config models` would print them. Markers are the real ones, asked of the
// Python classifier, so a test of the router is a test of what ships.
import { execFileSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';

const ROOT = fileURLToPath(new URL('..', import.meta.url));

export function realMarkers() {
  const code = 'import json, agent.failover; print(json.dumps(agent.failover.marker_sources()))';
  return JSON.parse(execFileSync('python3', ['-c', code], {
    encoding: 'utf8', env: { ...process.env, PYTHONPATH: `${ROOT}ai/lib` },
  }));
}

const ref = (provider, id, level = null) => ({ provider, id, level });

export const TIERS = {
  deep: ref('anthropic', 'claude-opus-5-5', 'high'),
  standard: ref('anthropic', 'claude-sonnet-5-5', 'medium'),
  light: ref('anthropic', 'claude-haiku-5-5', 'low'),
};

export const BACKUPS = {
  standard: [ref('anthropic', 'claude-sonnet-4-6', 'medium'), ref('xai', 'grok-4.6', 'high')],
  deep: [ref('xai', 'grok-4.6', 'high')],
};

const key = (m) => `${m.provider}/${m.id}`;

export async function fakeRouter({ tiers = TIERS, backups = BACKUPS, unavailable = [], entries = [] } = {}) {
  const { wire } = await import(`${ROOT}ai/pi/extensions/model-router/wire.ts`);
  const handlers = {};
  let definition;
  const notices = [];
  const loads = { failover: 0 };
  wire(
    {
      registerVirtualModel(d) { definition = d; },
      on(event, fn) { handlers[event] = fn; },
      registerCommand() {},
      async setModel() { return true; },
      setThinkingLevel() {},
      sendUserMessage() {},
    },
    {
      loadTiers: () => tiers,
      loadPartialTiers: () => tiers,
      loadFailover: () => { loads.failover += 1; return { backups, markers: realMarkers() }; },
      planFileTest: () => () => false,
      mutatingBashTest: () => () => false,
    },
  );
  const all = [...Object.values(tiers), ...Object.values(backups).flat()].filter((m) => !unavailable.includes(key(m)));
  const ctx = {
    cwd: '/tmp',
    ui: { setStatus() {}, notify(msg, level) { notices.push({ msg, level }); } },
    model: { provider: 'workbench', id: 'auto' },
    sessionManager: { getEntries: () => entries, getBranch: () => entries },
    modelRegistry: {
      find: (provider, id) => ({ provider, id, contextWindow: 1000000 }),
      getAvailable: () => all.map((m) => ({ provider: m.provider, id: m.id })),
    },
  };
  const route = async (request) => {
    const res = await definition.route({ thinkingLevel: 'medium', messages: [], ...request }, ctx);
    return key(res.model);
  };
  return { route, handlers, ctx, notices, loads };
}

export const failedOn = (provider, id, errorMessage) => ({
  model: { provider, id }, thinkingLevel: 'medium', message: { stopReason: 'error', errorMessage },
});

export const QUOTA_TEXT =
  '429 {"error":{"code":429,"message":"Quota exceeded for aiplatform.googleapis.com/online_prediction","status":"RESOURCE_EXHAUSTED"}}';

/** A `agent_before_settle` event whose last context entry is an errored assistant reply. */
export function settleEvent({ provider, model, errorMessage, outcome = 'error', id = 'e1' }) {
  const message = { role: 'assistant', stopReason: 'error', errorMessage, provider, model, content: [] };
  return {
    type: 'agent_before_settle', outcome, entries: [], continue: false,
    context: { contextEntries: [
      { sourceEntry: { id: 'u1', type: 'message', message: { role: 'user', content: 'hi' } }, messages: [{ role: 'user' }] },
      { sourceEntry: { id, type: 'message', message }, messages: [message] },
    ] },
  };
}
