#!/usr/bin/env bats
# Panel vs fullscreen vs tab: render's shell decides whether an open PR is prs-detail alone.
bats_require_minimum_version 1.5.0
# select-on: ai/herdr/app/mods/prs/*.js ai/herdr/app/mods/_lib/*.js ai/herdr/app/mods/_ui/*.js tests/herdr_app_host_helper.bash

setup() {
  load 'test_helper'
  common_setup
  load 'herdr_app_host_helper'
  export NODE_COMPILE_CACHE="$BATS_FILE_TMPDIR/node-compile-cache"
  _host_setup
}
teardown() { common_teardown; }

@test "render: panel detail is prs-detail without prs; fullscreen and tab wrap it; expanded fullscreen is prs-detail alone" {
  _host "
    const { pane } = await import(M + '/_ui/ui.js');
    const { default: PrsBoard } = await import(M + '/board_view.js'); const { resetSharedBoard } = await import(M + '/_lib/board_shared.js');
    const pr = { repoSlug: 'a/b', number: 1, title: 't' };
    const fsOn = {
      id: 'root',
      children: [
        { id: 'main', hidden: true },
        { id: 'panel', children: [{ id: 'panel-body', active: 'prs-panel' }] },
      ],
    };
    const shot = (props, layoutRoot, expanded = false) => {
      H.props = () => props;
      H.layout = () => layoutRoot;
      const b = (resetSharedBoard(), new PrsBoard());
      const host = fakeCx();
      b.init({}, host.cx);
      b.size = { width: 800, height: 800 };
      b.selectedId = 'pr-a/b#1';
      b.selectedPr = pr;
      b.prExpanded = expanded;
      b.stateView = () => ({
        prs: [pr], repoStates: [], repos: 1, errors: [], loading: false, me: '',
        slug: 'a/b', repoSlugs: ['a/b'],
      });
      b.detailView = () => pane('prs-detail');
      b.workflows.show = () => {};
      globalThis.__gpuiRecord = [];
      b.render(host.cx);
      const ids = [...new Set(globalThis.__gpuiRecord.map((e) => e.id).filter(Boolean))];
      return { prs: ids.includes('prs'), detail: ids.includes('prs-detail') };
    };
    out({
      panel: shot({ placement: 'panel' }, {}),
      fullscreen: shot({ placement: 'panel' }, fsOn),
      tab: shot({}, {}),
      expanded: shot({ placement: 'panel' }, fsOn, true),
    });"
  [ "$status" -eq 0 ]
  [ "$output" = '{"panel":{"prs":false,"detail":true},"fullscreen":{"prs":true,"detail":true},"tab":{"prs":true,"detail":true},"expanded":{"prs":false,"detail":true}}' ]
}

@test "toggleDetailExpand: panel enters fullscreen as expanded; collapse exits" {
  _host "
    const { default: PrsBoard } = await import(M + '/board_view.js'); const { resetSharedBoard } = await import(M + '/_lib/board_shared.js');
    const runs = [];
    H.run = (command, args) => runs.push(command);
    H.props = () => ({ placement: 'panel' });
    H.layout = () => ({});
    const b = (resetSharedBoard(), new PrsBoard());
    b.init({}, fakeCx().cx);
    b.toggleDetailExpand();
    const afterOpen = { expanded: b.prExpanded, entered: b.expandedEnteredFs, runs: [...runs] };
    runs.length = 0;
    b.toggleDetailExpand();
    out({ afterOpen, afterClose: { expanded: b.prExpanded, entered: b.expandedEnteredFs, runs: [...runs] } });"
  [ "$status" -eq 0 ]
  jq -e '.afterOpen.expanded == true and .afterOpen.entered == true and (.afterOpen.runs | index("layout.hide")) != null and .afterClose.expanded == false and .afterClose.entered == false and (.afterClose.runs | index("layout.show")) != null' <<<"$output"
}

@test "toggleDetailExpand: already fullscreen expands without enter or exit" {
  _host "
    const { default: PrsBoard } = await import(M + '/board_view.js'); const { resetSharedBoard } = await import(M + '/_lib/board_shared.js');
    const runs = [];
    H.run = (command) => runs.push(command);
    H.props = () => ({ placement: 'panel' });
    H.layout = () => ({
      id: 'root',
      children: [
        { id: 'main', hidden: true },
        { id: 'panel', children: [{ id: 'panel-body', active: 'prs-panel' }] },
      ],
    });
    const b = (resetSharedBoard(), new PrsBoard());
    b.init({}, fakeCx().cx);
    b.toggleDetailExpand();
    const afterOpen = { expanded: b.prExpanded, entered: b.expandedEnteredFs, runs: [...runs] };
    runs.length = 0;
    b.toggleDetailExpand();
    out({ afterOpen, afterClose: { expanded: b.prExpanded, entered: b.expandedEnteredFs, runs: [...runs] } });"
  [ "$status" -eq 0 ]
  jq -e '.afterOpen.expanded == true and .afterOpen.entered == false and (.afterOpen.runs | length) == 0 and .afterClose.expanded == false and (.afterClose.runs | length) == 0' <<<"$output"
}

@test "closeDetail: expanded-from-panel exits fullscreen; already-fullscreen does not" {
  _host "
    const { default: PrsBoard } = await import(M + '/board_view.js'); const { resetSharedBoard } = await import(M + '/_lib/board_shared.js');
    const runs = [];
    H.run = (command) => runs.push(command);
    H.props = () => ({ placement: 'panel' });
    H.layout = () => ({});
    const b = (resetSharedBoard(), new PrsBoard());
    b.init({}, fakeCx().cx);
    b.selectedId = 'pr-a/b#1';
    b.selectedPr = { repoSlug: 'a/b', number: 1 };
    b.prExpanded = true;
    b.expandedEnteredFs = true;
    b.closeDetail();
    const fromPanel = { id: b.selectedId, expanded: b.prExpanded, entered: b.expandedEnteredFs, runs: [...runs] };
    runs.length = 0;
    b.selectedId = 'pr-a/b#1';
    b.selectedPr = { repoSlug: 'a/b', number: 1 };
    b.prExpanded = true;
    b.expandedEnteredFs = false;
    b.closeDetail();
    out({ fromPanel, fromSplit: { id: b.selectedId, expanded: b.prExpanded, entered: b.expandedEnteredFs, runs: [...runs] } });"
  [ "$status" -eq 0 ]
  jq -e '.fromPanel.id == null and .fromPanel.expanded == false and .fromPanel.entered == false and (.fromPanel.runs | index("layout.show")) != null and .fromSplit.id == null and .fromSplit.expanded == false and (.fromSplit.runs | length) == 0' <<<"$output"
}

@test "crumbs back carrot clicks the parent ancestor" {
  _host "
    const { crumbs } = await import(M + '/_ui/ui.js');
    const { CONTROL } = await import(M + '/_lib/tokens.js');
    const hits = [];
    globalThis.__gpuiRecord = [];
    crumbs([
      { id: 'crumb-hub', label: 'Workbench', onClick: () => hits.push('hub') },
      { id: 'crumb-prs', label: 'PRs', onClick: () => hits.push('prs') },
      { id: 'crumb-pr', label: 'a/b#1' },
    ]);
    const back = globalThis.__gpuiRecord.find((e) => e.id === 'crumb-back');
    back?.click?.();
    globalThis.__gpuiRecord = [];
    crumbs([{ id: 'crumb-prs', label: 'PRs' }]);
    const lonely = globalThis.__gpuiRecord.some((e) => e.id === 'crumb-back');
    out({ hasBack: Boolean(back?.click), hits, lonely, backW: back?.w, h: CONTROL.h });"
  [ "$status" -eq 0 ]
  jq -e '.hasBack == true and .hits == ["prs"] and .lonely == false and .backW == .h' <<<"$output"
}

@test "split detail is a framed window on the surface; the list side is tinted hover; board and rail alike" {
  _host "
    const { pane } = await import(M + '/_ui/ui.js');
    const { RADIUS, SP } = await import(M + '/_lib/tokens.js');
    const { default: PrsBoard } = await import(M + '/board_view.js');
    H.theme = () => ({ surface: 'SURF', hover: 'HOVR', input: 'OUTL', border: 'HAIR', background: 'CANV' });
    const pr = { repoSlug: 'a/b', number: 1, title: 't' };
    const shot = (width) => {
      const b = new PrsBoard();
      b.init({}, fakeCx().cx);
      b.size = { width, height: 800 };
      b.selectedId = 'pr-a/b#1';
      b.selectedPr = pr;
      b.stateView = () => ({
        prs: [pr], repoStates: [], repos: 1, errors: [], loading: false, me: '',
        slug: 'a/b', repoSlugs: ['a/b'],
      });
      b.detailView = () => pane('prs-detail');
      b.workflows.show = () => {};
      globalThis.__gpuiRecord = [];
      b.render(fakeCx().cx);
      const rec = globalThis.__gpuiRecord;
      const frame = rec.find((e) => e.id === 'prs-detail-frame');
      const detail = rec.find((e) => e.id === 'prs-detail');
      const holds = (e, x) => e.children.some((c) => c?.__el === x);
      const inset = rec.find((e) => holds(e, frame));
      const row = rec.find((e) => holds(e, inset));
      return {
        inset: inset?.p, insetFull: inset?.h_full === true, frameBg: frame?.bg, frameBorder: frame?.border_color, frameRadius: frame?.rounded,
        detailInFrame: holds(frame, detail), detailBg: detail?.bg,
        listTint: row?.children[0]?.__el?.bg, listFirst: row?.children.findIndex((c) => c?.__el === inset) > 0,
      };
    };
    out({ board: shot(800), rail: shot(400), card: RADIUS.card, sm: SP.sm });"
  [ "$status" -eq 0 ]
  jq -e '.card as $r | .sm as $sm | [.board, .rail] | all(.inset == $sm and .insetFull == true and .frameBg == "SURF" and .frameBorder == "OUTL" and .frameRadius == $r and .detailInFrame == true and .detailBg == "SURF" and .listTint == "HOVR" and .listFirst == true)' <<<"$output"
}
