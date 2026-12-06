/**
 * Deep-model expansion of the PRs-mod Focus box. Pure: argv, JSON parse, and
 * the launch/button state machine. The mod owns GPUI and the exec call.
 */

export const FOCUS_EXPAND_FEATURE = 'focus-expand';

// Above herdr's 30 s exec default so models.deep with medium thinking can finish.
export const EXPAND_TIMEOUT_MS = 90_000;

function textOf(value) {
  return typeof value === 'string' ? value : '';
}

export function focusArgv(number, repoDir, text) {
  return [
    'pr', '--repo-dir', repoDir, '--pr', String(number),
    'focus', '--focus', textOf(text).trim(), '--json',
  ];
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
  if (!(features ?? []).includes(FOCUS_EXPAND_FEATURE)) {
    return {
      enabled: false, label,
      reason: 'Update pr on this machine to expand focus (otto-workbench sync)',
    };
  }
  if (!repoDir) {
    return { enabled: false, label, reason: 'No checkout for this repo' };
  }
  if (!trimmed) {
    return { enabled: false, label, reason: null };
  }
  if (expanding || mode === 'expanding') {
    return { enabled: false, label: 'Expand', reason: null };
  }
  return { enabled: true, label, reason: null };
}

export function expandErrorMessage(error) {
  const kind = error?.kind;
  const msg = error?.message ?? '';
  if (kind === 'timeout') return 'Timed out expanding focus.';
  if (kind === 'outdated' || /invalid choice: ['"]focus['"]/i.test(msg)) {
    return 'Update pr on this machine to expand focus (otto-workbench sync).';
  }
  return msg || 'Could not expand focus.';
}
