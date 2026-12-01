import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
LIB_DIR = REPO_ROOT / "ai" / "lib"
if str(LIB_DIR) not in sys.path:
    sys.path.insert(0, str(LIB_DIR))

from batch.watch import WatchState  # noqa: E402
from batch.watch_state import load, save  # noqa: E402


def test_save_roundtrip(tmp_path):
    p = tmp_path / "watch.json"
    state = WatchState(paged={("o/r#1", "ci_failing:ci")})
    save(state, p)
    assert load(p).paged == state.paged


def test_load_missing_returns_empty(tmp_path):
    assert load(tmp_path / "missing.json").paged == set()


def test_load_corrupt_returns_empty(tmp_path):
    p = tmp_path / "watch.json"
    p.write_text("{not json")
    assert load(p).paged == set()


def test_load_unknown_schema_returns_empty(tmp_path):
    p = tmp_path / "watch.json"
    p.write_text('{"schema_version": 99, "paged": ["o/r#1\\tci_failing:ci"]}')
    assert load(p).paged == set()
