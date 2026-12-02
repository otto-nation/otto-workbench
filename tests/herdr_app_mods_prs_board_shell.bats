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

@test "render: panel detail is prs-detail without prs; fullscreen and tab wrap prs-detail in prs" {
  _host "
    const { pane } = await import(M + '/_ui/ui.js');
    const { default: PrsBoard } = await import(M + '/board_view.js');
    const pr = { repoSlug: 'a/b', number: 1, title: 't' };
    const fsOn = {
      id: 'root',
      children: [
        { id: 'main', hidden: true },
        { id: 'panel', children: [{ id: 'panel-body', active: 'prs-panel' }] },
      ],
    };
    const shot = (props, layoutRoot) => {
      H.props = () => props;
      H.layout = () => layoutRoot;
      const b = new PrsBoard();
      const host = fakeCx();
      b.init({}, host.cx);
      b.size = { width: 800, height: 800 };
      b.selectedId = 'pr-a/b#1';
      b.selectedPr = pr;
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
    });"
  [ "$status" -eq 0 ]
  [ "$output" = '{"panel":{"prs":false,"detail":true},"fullscreen":{"prs":true,"detail":true},"tab":{"prs":true,"detail":true}}' ]
}
