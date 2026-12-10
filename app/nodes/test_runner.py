"""Test Runner node: write the patched test and run Playwright."""

from pathlib import Path

import structlog

from app.config import settings
from app.evidence import add_loop_event, update_latest_candidate
from app.preprocess.ambiguous_target import ambiguous_replacements
from app.preprocess.aria_snapshot import read_failure_snapshot_with_source
from app.preprocess.error_log_parser import (
    FailureIdentity,
    first_failure_identity,
    parse_error_log,
)
from app.runner import run_playwright
from app.state import AgentState
from app.utils.files import atomic_write

logger = structlog.get_logger(__name__)


def _context_versions() -> dict[Path, int]:
    """Every readable failure context under the results directory, with its modification time.

    One that can't be read (removed while listing, or in a folder that can't be entered) is
    skipped: this snapshot of the results must never stop the test run itself.
    """
    results = Path(settings.test_results_dir)
    if not results.is_dir():
        return {}
    versions: dict[Path, int] = {}
    for context in results.rglob("*error-context*.md"):
        try:
            versions[context.resolve()] = context.stat().st_mtime_ns
        except OSError as exc:
            logger.warning("failure_context_skipped", path=str(context), error=str(exc))
    return versions


def _failure_snapshot_since(
    test_path: Path, before: dict[Path, int], failure: FailureIdentity
) -> tuple[str, str]:
    """The page snapshot this run wrote for the failure it reports, and its source, or none.

    ``before`` is every context as it was before the run: one this run did not create or
    rewrite belongs to an earlier failure, and one for another failing test belongs to that
    test. Returning nothing then keeps the next diagnosis from pairing this run's log with a
    different page.
    """
    snapshot, source = read_failure_snapshot_with_source(
        Path(settings.test_results_dir), test_path, failure
    )
    if source is None or before.get(source.resolve()) == source.stat().st_mtime_ns:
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

    before = _context_versions()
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

    rejected = update_latest_candidate(
        state, test_passed=False, outcome="rejected", rejection="test_failed"
    )
    history = add_loop_event(state, "test_runner", "failed")
    if state.get("memory_report", {}).get("active", False):
        # A rejected history candidate is a cache miss. The original code is restored, so its
        # own failure stays the evidence the model plans from: this run only tested the cached
        # selector, and an ambiguity it hit belongs to that selector, not to the test.
        logger.info("memory_candidate_rejected", stage="test_runner")
        atomic_write(Path(path), state["original_code"])
        logger.info("test_runner_failed", loop_count=state["loop_count"], memory_candidate=True)
        return {
            "is_success": False,
            "current_code": state["original_code"],
            "loop_count": state["loop_count"],
            "evidence_candidates": rejected,
            "evidence_history": history,
        }
    next_count = state["loop_count"] + 1
    dom_snapshot, snapshot_source = _failure_snapshot_since(
        Path(path), before, first_failure_identity(log)
    )
    ambiguous = ambiguous_replacements(log, state["dom_diff_context"])
    logger.info(
        "test_runner_failed",
        loop_count=next_count,
        snapshot_refreshed=bool(dom_snapshot),
        ambiguous_candidates=len(ambiguous),
    )
    return {
        "is_success": False,
        "current_code": state["current_code"],
        "error_log": parse_error_log(log),
        "dom_snapshot": dom_snapshot,
        "dom_snapshot_source": snapshot_source,
        "ambiguous_candidates": ambiguous,
        "loop_count": next_count,
        "evidence_candidates": rejected,
        "evidence_history": history,
    }
