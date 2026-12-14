"""Tests for bin/local/validate-herdr-mods."""

from pathlib import Path

from conftest import load_script

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPT = REPO_ROOT / "bin" / "local" / "validate-herdr-mods"

vhm = load_script("validate_herdr_mods", SCRIPT)


def test_the_repo_mods_pass():
    assert vhm.main(["--quiet"]) == 0


def test_a_hardcoded_local_target_is_refused(tmp_path):
    page = tmp_path / "main.js"
    page.write_text("this.result = await loadPlans(exec, { on: null, cwd: null });\n")
    found = vhm.check_file(page)
    assert len(found) == 1
    assert "hardcoded { on: null }" in found[0].reason


def test_machines_js_may_name_the_local_sentinel():
    found = vhm.check_file(REPO_ROOT / "ai" / "herdr" / "app" / "mods" / "_lib" / "machines.js")
    assert found == []


def test_a_panel_that_imports_exec_without_an_owner_is_refused(tmp_path):
    panel = tmp_path / "orphan"
    panel.mkdir()
    (panel / "main.js").write_text(
        'import { exec } from "herdr";\nexport default class Orphan {}\n'
    )
    found = vhm.check_panel(panel)
    assert len(found) == 1
    assert "machineTargets" in found[0].reason


def test_a_second_filter_bar_class_is_refused(tmp_path):
    page = tmp_path / "view.js"
    page.write_text("export class FilterBar {}\n")
    found = vhm.check_file(page)
    assert len(found) == 1
    assert "FilterBar is owned by _ui/filter_bar.js" in found[0].reason
