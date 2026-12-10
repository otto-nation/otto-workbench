/**
 * Deep-model expansion of the PRs-mod Focus box. Pure: argv, result path, JSON parse, error
 * text and the launch/button state machine. The mod owns GPUI and the terminal that runs `pr
 * focus`; nothing here bounds how long that takes.
 */

export const FOCUS_EXPAND_FEATURE = 'focus-expand';
// `pr focus --out FILE`: the result is written to a file a background terminal leaves behind.
export const FOCUS_OUT_FEATURE = 'focus-out';

const OUTDATED_MESSAGE = 'Update pr on this machine to expand focus (otto-workbench sync)';

function textOf(value) {
  return typeof value === 'string' ? value : '';
}

// `out` is the absolute path `pr focus` writes its document to (a relative one would resolve
// against the terminal's cwd); without it the document goes to stdout.
export function focusArgv(number, repoDir, text, out = null) {
  const argv = [
    'pr', '--repo-dir', repoDir, '--pr', String(number),
    'focus', '--focus', textOf(text).trim(), '--json',
  ];
  if (typeof out === 'string' && out !== '') argv.push('--out', out);
  return argv;
}

// Where one expansion request leaves its result: a directory of its own under the machine's
// reviews root, so a remote `on` machine's file is read by the same route its review bodies are
// (and the reviews gc collects it once stale). Null when the root is unknown or the request id
// is not a plain token, so a caller never builds a path from a guess.
export function focusOutPath(reviewsRoot, requestId) {
  const root = textOf(reviewsRoot).replace(/\/+$/, '');
  const id = String(requestId ?? '');
  if (!root.startsWith('/') || !/^[A-Za-z0-9_-]+$/.test(id)) return null;
  return `${root}/focus-${id}/focus.json`;
}

export function parseExpandResult(stdout) {
  let value;
  try {
    value = JSON.parse(stdout ?? '');
  } catch (err) {
    return { ok: false, error: { kind: 'bad-json', message: String(err?.message ?? err) } };
  }
  if (value == null || typeof value !== 'object' || value.schema !== 1) {
    return { ok: false, error: { kind: 'bad-json', message: 'unexpected schema' } };
  }
  if (typeof value.focus !== 'string' || !value.focus.trim()) {
    return { ok: false, error: { kind: 'bad-json', message: 'missing focus' } };
  }
  const model = typeof value.model === 'string' ? value.model : '';
  return { ok: true, focus: value.focus, model };
}

export function initialFocusState() {
  return { mode: 'raw', source: '', text: null, model: null, error: null };
}

export function onFocusInputChange(state, rawInput) {
  const trimmed = textOf(rawInput).trim();
  if (trimmed === (state?.source ?? '')) return state;
  return { mode: 'raw', source: trimmed, text: null, model: null, error: null };
}

export function resolveLaunchFocus(state, rawInput, features) {
  const trimmed = textOf(rawInput).trim();
  const hasFeature = (features ?? []).includes(FOCUS_EXPAND_FEATURE);
  if (!trimmed) return { focus: '', expandFocus: false };
  if (state?.mode === 'expanded' && state.source === trimmed && state.text) {
    return { focus: state.text, expandFocus: false };
  }
  if (state?.mode === 'original' && state.source === trimmed) {
    return { focus: trimmed, expandFocus: false };
  }
  return { focus: trimmed, expandFocus: hasFeature };
}

export function expandButtonState({
  rawInput, expanding = false, features = [], repoDir = null, mode = 'raw',
} = {}) {
  const trimmed = textOf(rawInput).trim();
  const label = mode === 'expanded' ? 'Re-expand' : 'Expand';
  const have = features ?? [];
  if (!have.includes(FOCUS_EXPAND_FEATURE) || !have.includes(FOCUS_OUT_FEATURE)) {
    return { enabled: false, label, reason: OUTDATED_MESSAGE };
  }
  if (!repoDir) {
    return { enabled: false, label, reason: 'No checkout for this repo' };
  }
  if (!trimmed) {
    return { enabled: false, label, reason: null };
  }
  if (expanding || mode === 'expanding') {
    return { enabled: false, label: 'Expanding…', reason: null };
  }
  return { enabled: true, label, reason: null };
}

// The last non-blank line of a terminal's output: the reason a failed `pr focus` printed.
export function lastOutputLine(output) {
  const lines = textOf(output).split('\n').map((l) => l.trim()).filter(Boolean);
  return lines.length ? lines[lines.length - 1] : '';
}

// `error` is {kind, message} for a read/parse failure, or {exitCode, lastLine} for a terminal
// that ended without a result (exitCode null: it ended without one at all).
export function expandErrorMessage(error) {
  const kind = error?.kind;
  const msg = error?.message ?? '';
  const last = textOf(error?.lastLine).trim();
  if (kind === 'outdated' || /invalid choice: ['"]focus['"]|unrecognized arguments:.*--out/i.test(`${msg}\n${last}`)) {
    return `${OUTDATED_MESSAGE}.`;
  }
  if (error != null && 'exitCode' in error) {
    const why = error.exitCode == null ? 'ended unexpectedly' : `failed (exit ${error.exitCode})`;
    return last ? `Expanding focus ${why}: ${last}` : `Expanding focus ${why}.`;
  }
  return msg || 'Could not expand focus.';
}
