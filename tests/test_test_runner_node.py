import os
from pathlib import Path

import pytest

import app.nodes.test_runner as test_runner_node
from app.config import settings
from app.state import AgentState
from tests.factories import make_state

# Playwright's strict-mode failure, as a later step of a test could hit it after a first repair.
STRICT_MODE_LOG = """    Error: locator.click: Error: strict mode violation: getByRole('button', { name: 'Confirm' }) resolved to 2 elements:
        1) <button id="confirm-order">Confirm</button> aka locator('#confirm-order')
        2) <button id="confirm-gift">Confirm</button> aka locator('#confirm-gift')
    Call log:
      - waiting for getByRole('button', { name: 'Confirm' })
"""


def _failed_state(tmp_path: Path, **overrides: object) -> AgentState:
    test_file = tmp_path / "checkout.spec.ts"
    test_file.write_text("await page.click('#pay')\n", encoding="utf-8")
    return make_state(
        test_script_path=str(test_file),
        original_code="await page.click('#old-pay')\n",
        current_code="await page.click('#pay')\n",
        dom_snapshot="- button: Pay",
        dom_snapshot_source="first-run/error-context.md",
        **overrides,
    )


def _write_context(results: Path, page: str) -> Path:
    context = results / "checkout.spec-chromium" / "error-context.md"
    context.parent.mkdir(parents=True, exist_ok=True)
    context.write_text(f"# Page snapshot\n```yaml\n{page}\n```\n", encoding="utf-8")
    return context


def test_a_failed_run_hands_the_next_loop_the_page_it_failed_on(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    results = tmp_path / "test-results"
    monkeypatch.setattr(settings, "test_results_dir", str(results))

    def run(_path: str) -> tuple[bool, str]:
        # The first step now passes; the dialog it opens fails on its renamed button.
        context = _write_context(results, "- dialog:\n  - button: Place order")
        return False, (
            "  1) checkout.spec.ts:3:1 › pays ────\n\n"
            "    Error: locator.click: Timeout 5000ms exceeded.\n\n"
            f"    Error Context: {context}\n"
        )

    monkeypatch.setattr(test_runner_node, "run_playwright", run)

    result = test_runner_node.test_runner(_failed_state(tmp_path))

    assert "Place order" in result["dom_snapshot"]
    assert "Pay" not in result["dom_snapshot"]
    assert result["dom_snapshot_source"].endswith("error-context.md")
    assert result["current_code"] == "await page.click('#pay')\n"


def test_a_snapshot_from_an_earlier_run_is_never_paired_with_a_new_log(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    results = tmp_path / "test-results"
    monkeypatch.setattr(settings, "test_results_dir", str(results))
    stale = _write_context(results, "- button: Pay")
    os.utime(stale, (1_000_000_000, 1_000_000_000))
    # The log names `stale` as its own attachment, and the run leaves it untouched, so only
    # the freshness check can tell it belongs to an earlier failure.
    stale_log = (
        "  1) checkout.spec.ts:3:1 › pays ────\n\n"
        "    Error: locator.click: Timeout 5000ms exceeded.\n\n"
        f"    Error Context: {stale}\n"
    )
    monkeypatch.setattr(test_runner_node, "run_playwright", lambda _path: (False, stale_log))

    result = test_runner_node.test_runner(_failed_state(tmp_path))

    assert result["dom_snapshot"] == ""
    assert result["dom_snapshot_source"] == ""


def test_an_unreadable_old_context_never_stops_the_test_run(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # An old results folder that can be listed but not entered: its context is found, but
    # stat() is denied. The candidate must still be tested.
    results = tmp_path / "test-results"
    monkeypatch.setattr(settings, "test_results_dir", str(results))
    locked = results / "old-run" / "error-context.md"
    locked.parent.mkdir(parents=True)
    locked.write_text("# Page snapshot\n```yaml\n- button: Old\n```\n")
    real_stat = Path.stat

    def stat(self: Path, *args: object, **kwargs: object) -> os.stat_result:
        if self.name == "error-context.md" and self.parent.name == "old-run":
            raise PermissionError(13, "Permission denied", str(self))
        return real_stat(self, *args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(Path, "stat", stat)
    runs: list[str] = []
    monkeypatch.setattr(
        test_runner_node, "run_playwright", lambda path: (runs.append(path) is None, "")
    )

    result = test_runner_node.test_runner(_failed_state(tmp_path))

    assert result["is_success"] is True
    assert len(runs) == 1


def test_an_ambiguity_revealed_by_a_later_run_is_reported(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(settings, "test_results_dir", str(tmp_path / "test-results"))
    monkeypatch.setattr(test_runner_node, "run_playwright", lambda _path: (False, STRICT_MODE_LOG))

    result = test_runner_node.test_runner(_failed_state(tmp_path))

    assert result["ambiguous_candidates"] == ["#confirm-order", "#confirm-gift"]


def test_a_selector_hint_still_lifts_an_ambiguity_found_on_a_later_run(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(settings, "test_results_dir", str(tmp_path / "test-results"))
    monkeypatch.setattr(test_runner_node, "run_playwright", lambda _path: (False, STRICT_MODE_LOG))
    hint = {"type": "selector_hint", "value": "#confirm-order", "original": "#old-confirm"}

    result = test_runner_node.test_runner(_failed_state(tmp_path, dom_diff_context=[hint]))

    assert result["ambiguous_candidates"] == []


def test_memory_test_failure_restores_original_source(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    test_file = tmp_path / "login.spec.ts"
    original = "await page.click('#old')\n"
    candidate = "await page.click('#new')\n"
    test_file.write_text(original, encoding="utf-8")
    monkeypatch.setattr(test_runner_node, "run_playwright", lambda _: (False, "still failing"))
    state = make_state(
        test_script_path=str(test_file),
        original_code=original,
        current_code=candidate,
        memory_report={"active": True},
    )

    result = test_runner_node.test_runner(state)

    assert result["is_success"] is False
    assert result["current_code"] == original
    assert result["loop_count"] == 0
    assert test_file.read_text(encoding="utf-8") == original
    # The restored code's own failure stays the evidence; the cached selector's run is not it.
    assert {"error_log", "dom_snapshot", "ambiguous_candidates"}.isdisjoint(result)
