"""Test Runner node: write the patched test and run Playwright."""

import time
from pathlib import Path

import structlog

from app.config import settings
from app.evidence import add_loop_event, update_latest_candidate
from app.preprocess.ambiguous_target import ambiguous_replacements
from app.preprocess.aria_snapshot import read_failure_snapshot_with_source
from app.preprocess.error_log_parser import parse_error_log
from app.runner import run_playwright
from app.state import AgentState
from app.utils.files import atomic_write

logger = structlog.get_logger(__name__)


def _failure_snapshot_since(test_path: Path, started: float) -> tuple[str, str]:
    """The failure-time page snapshot this run wrote, and its source, or ``("", "")``.

    A snapshot older than the run belongs to an earlier failure. Returning nothing then keeps
    the next diagnosis from pairing this run's log with another run's page.
    """
    snapshot, source = read_failure_snapshot_with_source(Path(settings.test_results_dir), test_path)
    if source is None or source.stat().st_mtime < started:
        return "", ""
    return snapshot, str(source)


def test_runner(state: AgentState) -> dict:
    """Write ``current_code`` to disk and run Playwright via the shared runner.

    On pass returns ``{"is_success": True}``. On fail returns this run's evidence for the next
    loop: the re-parsed error log, the page snapshot the run wrote (or none), and the ambiguous
    targets in its log, so the router refuses an ambiguity that only this run revealed.
    """
    path = state["test_script_path"]
    logger.info("test_runner_started", test_script_path=path)
    atomic_write(Path(path), state["current_code"])

    started = time.time()
    passed, log = run_playwright(path)
    if passed:
        logger.info("test_runner_passed", loop_count=state["loop_count"])
        return {
            "is_success": True,
            "evidence_candidates": update_latest_candidate(
                state, test_passed=True, outcome="accepted"
            ),
            "evidence_history": add_loop_event(state, "test_runner", "passed"),
        }

    memory_candidate = state.get("memory_report", {}).get("active", False)
    if memory_candidate:
        logger.info("memory_candidate_rejected", stage="test_runner")
        atomic_write(Path(path), state["original_code"])
    next_count = state["loop_count"] if memory_candidate else state["loop_count"] + 1
    dom_snapshot, snapshot_source = _failure_snapshot_since(Path(path), started)
    ambiguous = ambiguous_replacements(log, state["dom_diff_context"])
    logger.info(
        "test_runner_failed",
        loop_count=next_count,
        snapshot_refreshed=bool(dom_snapshot),
        ambiguous_candidates=len(ambiguous),
    )
    return {
        "is_success": False,
        "current_code": state["original_code"] if memory_candidate else state["current_code"],
        "error_log": parse_error_log(log),
        "dom_snapshot": dom_snapshot,
        "dom_snapshot_source": snapshot_source,
        "ambiguous_candidates": ambiguous,
        "loop_count": next_count,
        "evidence_candidates": update_latest_candidate(
            state, test_passed=False, outcome="rejected", rejection="test_failed"
        ),
        "evidence_history": add_loop_event(state, "test_runner", "failed"),
    }
