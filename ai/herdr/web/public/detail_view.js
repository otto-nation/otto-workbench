// The PR detail: header, review cards (History/Files toggles), a reading screen, and one file's diff.
// Phase 2 adds the action bar and output panel through `slots`; Phase 4 the Batch tab.
import { badge, copyable, h, setChildren, status, tag, trustedMarkdown } from './dom.js';
import { emptyHistoryText, historyRows, listRows, relativeTime } from '../../app/mods/_lib/history.js';
import { MAX_LINES, summarize } from '../../app/mods/_lib/diff.js';
import { prPresentation, statsText } from '../../app/mods/_lib/pr_status.js';
import { fileMarkKind } from '../../app/mods/_lib/status.js';
import { copyFields, shortSha } from '../../app/mods/_lib/pr_link.js';
import { explainButtonState, explainViewState, renderExplainMarkdown } from '../../app/mods/_lib/pr_explain.js';
import { renderMarkdown } from '../lib/markdown.js';
import { prUrl, sortedFiles } from '../lib/view.js';

function header(pr, files, { onClose, onCloseReading, reading, slots, itemOf }) {
  const p = prPresentation(pr, { item: itemOf?.(pr) ?? null });
  const sum = files?.ok ? summarize(files.files) : null;
  const stats = sum ? statsText({ additions: sum.add, deletions: sum.del, files: sum.files }) : p.stats;
  const marks = [p.ci, p.decision, ...p.detail_issues, p.review, p.busy].filter(Boolean);
  const url = prUrl(pr);
  const copy = Object.fromEntries(copyFields(pr).map((f) => [f.key, f]));
  return h('div', { class: 'dhead' },
    h('div', { class: 'row' }, h('button', { class: 'btn mback', onclick: reading && onCloseReading ? onCloseReading : onClose }, '‹ Back'),
      (copy.ref ? copyable(copy.ref, p.ref, { cls: 'num' }) : h('span', { class: 'num' }, p.ref)), h('h2', {}, p.title), ...p.tags.map((name) => tag(name)),
      h('button', { class: 'icon-btn desk', title: 'Close', 'aria-label': 'Close', onclick: onClose }, '×')),
    h('div', { class: 'sub' }, h('span', {}, p.author),
      copy.branch ? copyable(copy.branch, p.branch, { cls: 'code' }) : h('span', { class: 'code' }, p.branch),
      p.base_branch ? h('span', { class: 'code' }, `→ ${p.base_branch}`) : null,
      copy.sha ? copyable(copy.sha, shortSha(copy.sha.value), { cls: 'code' }) : null,
      h('span', { class: 'meta add' }, stats.additions), h('span', { class: 'meta del' }, stats.deletions),
      h('span', { class: 'meta' }, stats.files),
      sum?.generated ? h('span', { class: 'meta' }, `excl. ${sum.generated} generated`) : null),
    marks.length ? h('div', { class: 'badges' }, marks.map(badge)) : null,
    h('div', { class: 'row desk-btns' }, slots?.headerButtons ?? null,
      copy.link ? copyable(copy.link, 'Copy link', { cls: 'btn' }) : null,
      url ? h('a', { class: 'btn', href: url, target: '_blank', rel: 'noopener noreferrer' }, 'View on GitHub ↗') : null));
}

function reviewBody(body) {
  if (body == null) return h('div', { class: 'inset muted' }, 'Loading…');
  if (body.ok === false) return h('div', { class: 'inset' }, status('fail', body.error?.message ?? 'Could not read the review', { role: 'body' }));
  if (body.text == null) return h('div', { class: 'inset muted' }, 'Review file not found — it may have been pruned');
  return trustedMarkdown(h('div', { class: 'inset body' }), renderMarkdown(body.text));
}

function historyCards(rows, { onToggleRun }) {
  return rows.map((r) =>
    h('button', { class: 'card run', type: 'button', onclick: () => onToggleRun(r.key) },
      h('div', { class: 'top' }, h('span', {}, r.verdict || 'review'), r.machine ? tag(r.machine) : null, h('span', { class: 'meta-text' }, r.when), h('span', { class: 'code' }, r.shortSha)),
      h('div', {}, r.findingsText),
      h('div', { class: 'top' }, status(r.post.status, r.post.label), r.healthStatus ? status(r.healthStatus, r.health) : null,
        r.costText ? h('span', { class: 'meta-text' }, r.costText) : null),
      r.modelsText ? h('div', { class: 'meta-text' }, r.modelsText) : null));
}

function descriptionPane(desc, { onRefreshDescription }) {
  const loading = desc == null || desc.loading;
  const content = loading ? h('div', { class: 'none' }, 'Loading description…')
    : desc.ok === false ? status('fail', desc.error?.message ?? 'Could not load PR description', { role: 'body' })
    : !desc.body.trim() ? h('div', { class: 'none' }, 'No description provided.')
    : trustedMarkdown(h('div', { class: 'inset body' }), renderMarkdown(desc.body));
  return [
    h('div', { class: 'row' }, h('button', { class: 'btn', type: 'button', disabled: loading, onclick: onRefreshDescription }, 'Refresh')),
    content,
  ];
}

function explainPane(pr, exp, state, { onGenerateExplain }) {
  const loading = exp == null || exp.loading;
  const running = Boolean(exp?.running);
  const doc = exp?.doc ?? null;
  const view = explainViewState({ doc, headSha: pr.headSha ?? '' });
  const btn = explainButtonState({
    features: pr.features ?? [], repoDir: pr.hasCheckout ? 'checkout' : null, running, hasDoc: Boolean(doc),
  });
  const metaParts = doc ? [
    doc.model || null,
    doc.head_sha ? shortSha(doc.head_sha) : null,
    doc.generated_at ? relativeTime(doc.generated_at, state.now) : null,
  ].filter(Boolean) : [];
  return [
    h('div', { class: 'row' },
      h('button', { class: 'btn', type: 'button', disabled: loading || !btn.enabled, title: btn.reason ?? null, onclick: onGenerateExplain }, btn.label),
      running ? status('running', 'Generating…', { role: 'body' }) : null,
      !running && exp?.error ? status('fail', exp.error, { role: 'body' }) : null,
      view.kind === 'stale' && view.staleNote ? status('warn', view.staleNote, { role: 'body' }) : null),
    loading && !doc ? h('div', { class: 'none' }, 'Loading explanation…')
      : !doc && !running ? h('div', { class: 'none' }, 'No explanation yet — click Generate to summarize before/after changes.')
      : null,
    doc ? trustedMarkdown(h('div', { class: 'inset body' }), renderMarkdown(renderExplainMarkdown(doc))) : null,
    metaParts.length ? h('div', { class: 'meta-text' }, metaParts.join(' · ')) : null,
  ];
}

function reviewPane(pr, state, handlers) {
  const rows = historyRows((pr.reviewRuns ?? []).map((r) => r.run), state.now, state.name);
  if (!rows.length) return [h('div', { class: 'none' }, emptyHistoryText(pr.myReviewState))];
  if (state.openKey) {
    return [
      h('div', { class: 'row' }, h('button', { class: 'btn', onclick: handlers.onCloseReading }, '← Reviews')),
      reviewBody(state.bodies.get(state.openKey)),
    ];
  }
  return historyCards(listRows(rows, state.historyOpen), handlers);
}

function fileList(files, { onPick }) {
  if (files == null) return [h('div', { class: 'none' }, 'Loading…')];
  if (files.ok === false) return [status('fail', files.error?.message ?? 'Could not load changed files', { role: 'body' })];
  if (!files.files.length) return [h('div', { class: 'none' }, 'No changed files')];
  return sortedFiles(files.files).map((f) => {
    const parts = f.path.split('/');
    const name = parts.pop();
    return h('button', { class: `file${f.generated ? ' gen' : ''}`, type: 'button', onclick: () => onPick(f.path) },
      h('span', { class: `st ${fileMarkKind(f.status)}` }, f.status),
      h('span', { class: 'p' }, h('span', { class: 'dir trunc' }, parts.length ? `${parts.join('/')}/` : ''), h('span', { class: 'trunc' }, name)),
      f.generated ? h('span', { class: 'gen-note' }, 'generated') : null,
      f.add > 0 ? h('span', { class: 'add' }, `+${f.add}`) : null, f.del > 0 ? h('span', { class: 'del' }, `-${f.del}`) : null);
  });
}

const ROW_CLASS = { '@': 'h', '+': 'a', '-': 'd' };

function diffView(path, diff, { onBack }) {
  const note = diff == null ? 'Loading…' : diff.error ? diff.error : diff.rows == null ? 'No text diff for this file (binary or too large)' : null;
  return [
    h('div', { class: 'row' }, h('button', { class: 'btn', onclick: onBack }, '← Files'), h('span', { class: 'code trunc' }, path)),
    note ? h('div', { class: 'none' }, note)
      : h('div', { class: 'diff', dataset: { scroll: 'diff' } }, diff.rows.map((r) => h('div', { class: ROW_CLASS[r.kind] ?? '' },
        h('span', { class: 'g' }, r.number === undefined ? '' : String(r.number)), r.kind === '@' ? r.text : `${r.kind || ' '}${r.text}`))),
    diff?.truncated ? h('div', { class: 'meta-text' }, `Showing the first ${MAX_LINES.toLocaleString('en-US')} lines`) : null,
  ];
}

export function renderDetail(el, pr, state, handlers) {
  el.classList.toggle('open', Boolean(pr));
  document.body.classList.toggle('detail-open', Boolean(pr));
  if (!pr) { el.replaceChildren(); return; }
  const batchTab = state.slots?.batchTab ?? null;
  const tab = state.tab === 'batch' && !batchTab ? 'review' : state.tab;
  const filesOn = tab === 'files';
  const batchOn = tab === 'batch';
  const descOn = tab === 'description';
  const explainOn = tab === 'explain';
  const reading = !filesOn && !descOn && !explainOn && !batchOn && Boolean(state.openKey);
  const body = filesOn
    ? (state.openFile ? diffView(state.openFile, state.diff, handlers) : fileList(state.files, handlers))
    : descOn ? descriptionPane(state.description, handlers)
    : explainOn ? explainPane(pr, state.explain, state, handlers)
    : batchOn ? batchTab
      : reviewPane(pr, state, handlers);
  setChildren(el,
    header(pr, state.files, { ...handlers, slots: state.slots, reading }),
    state.slots?.actionBar ?? null,
    state.slots?.output ?? null,
    reading ? null : h('div', { class: 'tabs' },
      h('button', { class: `btn${state.historyOpen && !filesOn && !descOn && !explainOn && !batchOn ? ' on' : ''}`, type: 'button', onclick: () => handlers.onToggleHistory() }, 'History'),
      h('button', { class: `btn${filesOn ? ' on' : ''}`, type: 'button', onclick: () => handlers.onTab(filesOn ? 'review' : 'files') }, 'Files'),
      h('button', { class: `btn${descOn ? ' on' : ''}`, type: 'button', onclick: () => handlers.onTab(descOn ? 'review' : 'description') }, 'Description'),
      h('button', { class: `btn${explainOn ? ' on' : ''}`, type: 'button', onclick: () => handlers.onTab(explainOn ? 'review' : 'explain') }, 'Explain'),
      batchTab ? h('button', { class: `btn${batchOn ? ' on' : ''}`, type: 'button', onclick: () => handlers.onTab(batchOn ? 'review' : 'batch') }, 'Batch') : null),
    h('div', { class: 'scroll', dataset: { scroll: 'detail' } }, body),
  );
}
