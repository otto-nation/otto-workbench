// The detail's action bar (desktop) and phone bar (compact): the herdr-app mod's rule for what a PR
// offers right now (_lib/actions.js actionsFor), drawn as buttons. The page holds no checkout path, so
// the rule runs here with a stand-in for it; the server runs it again on the real record before
// anything starts (server/actions.js), and a write to GitHub asks first on both sides.
import { actionBarWarn, actionsFor } from '../../app/mods/_lib/actions.js';
import { h } from './dom.js';

export const freshAct = () => ({ busy: false, confirm: null, sheet: false, focus: '' });

// Enabled actions as buttons; when none is enabled, the first reason says why.
// Head-moved still leaves Re-run on, so the warn is a caption beside the buttons.
export function pageActions(pr, act) {
  const run = (pr.reviewRuns ?? [])[0]?.run ?? null;
  const headMoved = Boolean(pr.hasNewChangesSinceReview);
  const all = actionsFor({
    repo: pr.repoSlug, number: pr.number, repoDir: pr.hasCheckout ? 'checkout' : null,
    run, headMoved,
    batchBusy: Boolean(pr.busy) || act.busy, live: pr.reviewing ? 'live' : null,
    features: pr.features ?? [], own: Boolean(pr.isMine), lock: pr.lock ?? null,
    focus: act.focus,
  // cancel and watch have no argv: they drive a herdr terminal the page does not have.
  }).filter((a) => a.argv);
  return {
    on: all.filter((a) => a.enabled),
    why: all.find((a) => !a.enabled) ?? null,
    warn: actionBarWarn(all),
  };
}

const confirmRow = (act, { onConfirm, onCancel }, cls) => [
  h('div', { class: cls }, act.confirm.confirm.message),
  h('button', { class: 'btn solid', type: 'button', onclick: () => onConfirm(act.confirm) }, `Confirm: ${act.confirm.label}`),
  h('button', { class: 'btn', type: 'button', onclick: onCancel }, 'Cancel'),
];

// Returns the slots renderDetail reads: actionBar and phoneBar.
export function actionSlots(pr, act, handlers) {
  const { on, why, warn } = pageActions(pr, act);
  const btn = (a, cls = 'btn') => h('button', { class: cls, type: 'button', disabled: act.busy, onclick: () => handlers.onRun(a) }, a.label);
  if (act.confirm) {
    return {
      actionBar: h('div', { class: 'actions' }, confirmRow(act, handlers, 'msg')),
      phoneBar: h('div', { class: 'mbar' }, confirmRow(act, handlers, 'msg')),
    };
  }
  const note = act.busy ? 'Starting…' : on.length ? warn : (why?.reason ?? null);
  const [first, ...rest] = on;
  const caption = note ? h('span', { class: 'meta-text' }, note) : null;
  const showFocus = on.some((a) => a.id === 'review' || a.id === 'rerun');
  const focus = showFocus
    ? h('input', { class: 'input', type: 'text', placeholder: 'Focus', value: act.focus ?? '',
      oninput: (e) => handlers.onFocus?.(e.target.value) })
    : null;
  return {
    actionBar: h('div', { class: 'actions' }, focus, on.map((a) => btn(a)), caption),
    phoneBar: h('div', { class: 'mbar' },
      focus,
      first ? btn(first, 'btn solid') : h('span', { class: 'msg meta-text' }, note ?? ''),
      rest.length ? h('button', { class: 'btn more', type: 'button', 'aria-label': 'More actions', 'aria-expanded': act.sheet ? 'true' : 'false',
        onclick: () => handlers.onSheet(!act.sheet) }, '•••') : null,
      rest.length ? h('div', { class: `sheet${act.sheet ? ' open' : ''}` }, rest.map((a) => btn(a))) : null),
  };
}
