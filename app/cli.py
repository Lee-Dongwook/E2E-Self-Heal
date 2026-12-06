"""CLI core: the single entry point for a repair run (also what CI invokes)."""

import difflib
import json
import os
import subprocess
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from functools import partial
from importlib.metadata import version as package_version
from pathlib import Path
from typing import Protocol, cast

import structlog
import typer
from rich.console import Console
from rich.markup import escape
from rich.panel import Panel
from rich.progress import (
    BarColumn,
    MofNCompleteColumn,
    Progress,
    SpinnerColumn,
    TextColumn,
    TimeElapsedColumn,
    TimeRemainingColumn,
)
from rich.syntax import Syntax
from rich.table import Table
from typer.core import TyperGroup

from app.architecture_benchmark import (
    ArchitectureComparisonReport,
    CorpusRevision,
    SystemName,
    build_comparison_report,
    execute_one_shot_scenario,
    run_architecture_comparison,
)
from app.benchmark import run_example_benchmark
from app.config import settings
from app.evidence import build_evidence_bundle, build_unavailable_evidence, mark_final_suite_failure
from app.graph import build_graph, build_review_graph
from app.healing_history import append_record, make_record
from app.logging import configure_logging
from app.notifications import notify_heal_outcome
from app.preprocess.ambiguous_target import ambiguous_replacements
from app.preprocess.aria_snapshot import read_failure_snapshot, read_failure_snapshot_with_source
from app.preprocess.diff_ast_analyzer import analyze_diff
from app.preprocess.error_log_parser import parse_error_log
from app.preprocess.failure_scanner import scan_failing_tests
from app.preprocess.selector_diff_check import untouched_failing_selector
from app.runner import run_playwright
from app.safety_benchmark import (
    ActualOutcome,
    CheckoutLockError,
    GateStatus,
    SafetyScenario,
    SafetyScenarioResult,
    ScenarioRestoreError,
    ScenarioSandboxError,
    assert_scenarios_writable,
    checkout_lock,
    corpus_revision,
    discover_safety_scenarios,
    execute_prepared_scenario,
    execute_safety_scenario,
    run_safety_benchmark,
)
from app.safety_parallel import ParallelSetupError, run_parallel_safety_benchmark
from app.safety_report import load_baseline, render_markdown, shortfall_summary
from app.sandbox import (
    SandboxViolation,
    assert_auto_discovered_target,
    assert_command_allowed,
    assert_read_allowed,
    assert_write_allowed,
)
from app.schemas import (
    HealResult,
    PatchInstruction,
    RefusalReason,
    RefusalReport,
    RepairSummary,
    ReviewFinding,
    ReviewReport,
    SelectorHint,
    SuiteSummary,
)
from app.shadow.runtime import run_shadow
from app.shadow.schemas import ShadowRunResult
from app.state import AgentState
from app.utils.files import atomic_write

WORKFLOW_TARGET_PATH = Path(".github/workflows/e2e-healer.yml")


class _DefaultCommandGroup(TyperGroup):
    """Route a bare invocation to `heal` so `e2e-healer <path>` keeps working."""

    default_command = "heal"

    def parse_args(self, ctx, args):
        if not args or (args[0] not in self.commands and not args[0].startswith("-")):
            args = [self.default_command, *args]
        return super().parse_args(ctx, args)


app = typer.Typer(
    help="AI-driven E2E test self-healing engine", cls=_DefaultCommandGroup, no_args_is_help=False
)
console = Console(stderr=True)
logger = structlog.get_logger(__name__)


@app.callback(invoke_without_command=True)
def main(
    shadow: bool = typer.Option(
        False, "--shadow", help="run the Shadow Testing runtime (under development)"
    ),
) -> None:
    """AI-driven E2E test self-healing engine."""
    if not shadow:
        return
    configure_logging(settings.log_level)
    logger.info("shadow_mode_invoked")

    result = run_shadow()
    if isinstance(result, ShadowRunResult):
        status = "passed" if result.is_success else "failed"
        renderable = (
            f"[bold]{status}[/bold] | matched={result.matched_count} "
            f"missed={result.missed_count} score={result.score:.2f}"
        )
    else:
        renderable = result
    console.print(Panel(renderable, title="Shadow Testing", border_style="yellow"))
    raise typer.Exit(code=0)


def _chdir_root(root: Path | None) -> None:
    """Anchor relative path resolution and subprocess cwd to ``root`` when provided.

    Programmatic callers (e.g. a Playwright Reporter) may run from an arbitrary working
    directory; ``--root`` is the explicit equivalent of a shell ``cd``. When omitted, the
    current directory is used.
    """
    if root is None:
        return
    if not root.is_dir():
        console.print(f"[red]--root is not a directory:[/red] {escape(str(root))}")
        raise typer.Exit(code=2)
    # Resolve the sandbox boundary against the ORIGINAL cwd before chdir, so a relative
    # workspace_root (the default ".") is not silently redefined to --root: the boundary
    # must stay where the process started.
    settings.workspace_root = str(Path(settings.workspace_root).expanduser().resolve())
    os.chdir(root)


def _read_diff(diff_file: Path | None, diff_base: str | None) -> str:
    if diff_file is not None:
        assert_read_allowed(diff_file)
        return diff_file.read_text()
    cmd = ["git", "diff", f"{diff_base}...HEAD"] if diff_base else ["git", "diff"]
    assert_command_allowed(cmd, reason="git_diff")
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, check=True)
    except FileNotFoundError as exc:
        logger.error("git_diff_failed", cmd=cmd, reason="git_not_found", error=str(exc))
        console.print(
            Panel(
                "git executable not found — is git installed and on PATH?",
                title="Cannot read git diff",
                border_style="red",
            )
        )
        raise typer.Exit(code=2) from exc
    except subprocess.CalledProcessError as exc:
        detail = (exc.stderr or "").strip() or "git exited with a non-zero status."
        logger.error(
            "git_diff_failed",
            cmd=cmd,
            returncode=exc.returncode,
            error=str(exc),
            stderr=detail,
        )
        console.print(
            Panel(
                f"{escape(detail)}\n\n"
                "Check that --diff-base is a valid ref and that this is a git repository.",
                title="Cannot read git diff",
                border_style="red",
            )
        )
        raise typer.Exit(code=2) from exc
    return result.stdout


def _render_diff(original: str, patched: str, path: str) -> None:
    text = "".join(
        difflib.unified_diff(
            original.splitlines(keepends=True),
            patched.splitlines(keepends=True),
            fromfile=f"a/{path}",
            tofile=f"b/{path}",
        )
    )
    console.print(Syntax(text, "diff", theme="ansi_dark") if text else "[dim]no changes[/dim]")


def _restore_original_file(path: Path, original_code: str) -> None:
    """Restore ``path`` to ``original_code`` if a candidate was left on disk.

    Best-effort: failures are logged, never masking the triggering exception.
    """
    try:
        if path.read_text() != original_code:
            atomic_write(path, original_code)
    except Exception as exc:  # restoring is best effort; the run's outcome stands
        logger.exception("restore_original_failed", test_script_path=str(path), error=str(exc))


def _heal_file(
    test_path: Path,
    raw_log: str,
    dom_diff_context: list[dict],
    dry_run: bool,
    memory_enabled: bool = True,
    *,
    diff_text: str = "",
) -> HealResult:
    assert_read_allowed(test_path)
    assert_write_allowed(test_path, reason="repair_target")
    original_code = test_path.read_text()
    parsed_error_log = parse_error_log(raw_log)
    dom_snapshot, snapshot_source = read_failure_snapshot_with_source(
        Path(settings.test_results_dir), test_path
    )
    initial_state: AgentState = {
        "test_script_path": str(test_path),
        "original_code": original_code,
        "current_code": original_code,
        "rollback_code": original_code,
        "error_log": parsed_error_log,
        "dom_diff_context": dom_diff_context,
        "untouched_selector": untouched_failing_selector(raw_log, diff_text),
        "ambiguous_candidates": ambiguous_replacements(raw_log, dom_diff_context),
        "dom_snapshot": dom_snapshot,
        "dom_snapshot_source": str(snapshot_source) if snapshot_source else "",
        "analysis_report": "",
        "memory_enabled": memory_enabled,
        "patch_instructions": {},
        "verification_report": {},
        "review_report": {},
        "evidence_candidates": [],
        "evidence_history": [],
        "loop_count": 0,
        "is_success": False,
    }
    logger.info("repair_run_started", test_script_path=str(test_path))
    # Restore the original for any non-committing outcome (failed loop, --dry-run,
    # post-write exception); commit only on a successful non-dry-run.
    committed = False
    try:
        final_state = cast(AgentState, build_graph().invoke(initial_state))
        _render_diff(original_code, final_state["current_code"], str(test_path))
        instructions = final_state["patch_instructions"] or {}
        evidence = build_evidence_bundle(final_state, initial_error_log=parsed_error_log)
        if final_state["is_success"]:
            summary: HealResult = RepairSummary(
                test_script_path=final_state["test_script_path"],
                is_success=True,
                loop_count=final_state["loop_count"],
                instructions=[PatchInstruction(**i) for i in instructions.get("instructions", [])],
                evidence=evidence,
            )
        else:
            summary = RefusalReport(
                test_script_path=final_state["test_script_path"],
                reason=final_state.get("refusal_reason", RefusalReason.INSUFFICIENT_EVIDENCE),
                loop_count=final_state["loop_count"],
                evidence=evidence,
            )
        committed = not dry_run and final_state["is_success"]
        if (
            memory_enabled
            and committed
            and isinstance(summary, RepairSummary)
            and final_state.get("memory_report", {}).get("source") != "memory"
        ):
            record = make_record(
                error_log=parsed_error_log,
                instructions=summary.instructions,
                test_script_path=summary.test_script_path,
                source="llm",
            )
            if record is not None:
                try:
                    if append_record(record):
                        logger.info("healing_recorded", test_script_path=summary.test_script_path)
                except Exception as exc:  # history is best effort, never fails a run
                    logger.warning(
                        "healing_record_not_saved",
                        test_script_path=summary.test_script_path,
                        error=str(exc),
                        exc_info=True,
                    )
        logger.info(
            "repair_run_finished",
            is_success=final_state["is_success"],
            loop_count=final_state["loop_count"],
            loop_budget=settings.max_loops,
            termination=summary.termination,
        )
        return summary
    finally:
        if not committed:
            _restore_original_file(test_path, original_code)


def _heal_suite(
    suite_target: str,
    dom_diff_context: list[dict],
    dry_run: bool,
    memory_enabled: bool = True,
    *,
    diff_text: str = "",
) -> SuiteSummary:
    passed, raw_log = run_playwright(suite_target)
    if passed:
        return SuiteSummary(total_failed=0, healed=0, is_success=True)
    results: list[HealResult] = []
    result_by_rel: dict[str, HealResult] = {}
    for rel in scan_failing_tests(raw_log):
        path = Path(rel)
        # Targets parsed from reporter output are untrusted: require them to resolve inside
        # the workspace (all modes except off) rather than authorizing an external path by
        # its basename.
        try:
            resolved = assert_auto_discovered_target(path)
        except SandboxViolation as exc:
            logger.warning("failing_test_sandbox_denied", path=rel, error=str(exc))
            # Keep the denied failure visible as an unresolved suite result rather than
            # silently dropping it, so the suite is not reported as fully healed.
            result = RefusalReport(
                test_script_path=rel,
                reason=RefusalReason.INSUFFICIENT_EVIDENCE,
                loop_count=0,
                evidence=build_unavailable_evidence(parse_error_log(raw_log), dom_diff_context),
            )
            results.append(result)
            result_by_rel[rel] = result
            continue
        # Use the validated canonical path for all filesystem access; keep the
        # workspace-relative value only for logging/display.
        if not resolved.exists():
            logger.warning("failing_test_not_found", path=rel)
            # Keep missing targets unresolved so suite totals remain accurate.
            result = RefusalReport(
                test_script_path=rel,
                reason=RefusalReason.INSUFFICIENT_EVIDENCE,
                loop_count=0,
                evidence=build_unavailable_evidence(parse_error_log(raw_log), dom_diff_context),
            )
            results.append(result)
            result_by_rel[rel] = result
            continue
        rerun_passed, focused_log = run_playwright(str(resolved))
        if rerun_passed:
            result = RepairSummary(
                test_script_path=rel,
                is_success=True,
                loop_count=0,
                evidence=build_unavailable_evidence(parse_error_log(raw_log), dom_diff_context),
            )
            results.append(result)
            result_by_rel[rel] = result
            continue
        result = _heal_file(
            resolved, focused_log, dom_diff_context, dry_run, memory_enabled, diff_text=diff_text
        )
        results.append(result)
        result_by_rel[rel] = result

    # Require a full-suite pass; dry runs are unverified previews.
    final_passed = not dry_run
    if final_passed and results:
        final_passed, final_log = run_playwright(suite_target)
        if not final_passed:
            # Preserve scanner order for deterministic JSON and notifications.
            final_failing = scan_failing_tests(final_log)
            if final_failing:
                for rel in final_failing:
                    if rel in result_by_rel:
                        existing_result = result_by_rel[rel]
                        if isinstance(existing_result, RepairSummary):
                            mark_final_suite_failure(existing_result, parse_error_log(final_log))
                    else:
                        result = RefusalReport(
                            test_script_path=rel,
                            reason=RefusalReason.INSUFFICIENT_EVIDENCE,
                            loop_count=0,
                            evidence=build_unavailable_evidence(
                                parse_error_log(final_log), dom_diff_context
                            ),
                        )
                        results.append(result)
                        result_by_rel[rel] = result
            else:
                # An unparseable final failure invalidates all repairs.
                for result in results:
                    if isinstance(result, RepairSummary):
                        mark_final_suite_failure(result, parse_error_log(final_log))

    healed = sum(1 for result in results if isinstance(result, RepairSummary) and result.is_success)
    return SuiteSummary(
        total_failed=len(results),
        healed=healed,
        is_success=len(results) > 0 and healed == len(results) and final_passed,
        results=results,
    )


def _review_file(test_path: Path, raw_log: str, dom_diff_context: list[dict]) -> ReviewReport:
    assert_read_allowed(test_path)
    current_code = test_path.read_text()
    initial_state: AgentState = {
        "test_script_path": str(test_path),
        "original_code": current_code,
        "current_code": current_code,
        "error_log": parse_error_log(raw_log),
        "dom_diff_context": dom_diff_context,
        "dom_snapshot": read_failure_snapshot(Path(settings.test_results_dir), test_path),
        "analysis_report": "",
        "patch_instructions": {},
        "verification_report": {},
        "review_report": {},
        "loop_count": 0,
        "is_success": False,
    }
    logger.info("review_run_started", test_script_path=str(test_path))
    final_state = build_review_graph().invoke(initial_state)
    review_result = final_state["review_report"]
    findings = [ReviewFinding(**f) for f in review_result.get("findings", [])]
    report = ReviewReport(
        test_script_path=str(test_path),
        findings=findings,
        has_findings=len(findings) > 0,
        is_complete=review_result.get("is_complete", True),
        error=review_result.get("error"),
    )
    logger.info("review_run_finished", finding_count=len(findings), is_complete=report.is_complete)
    return report


def _render_findings(report: ReviewReport) -> None:
    if not report.findings:
        console.print("[dim]no findings[/dim]")
        return
    table = Table(title="Source-level review findings", show_lines=True)
    table.add_column("File:Line", style="cyan", no_wrap=True)
    table.add_column("Root cause")
    table.add_column("Suggestion")
    table.add_column("Recommended selector", style="green")
    for finding in report.findings:
        table.add_row(
            f"{finding.file}:{finding.line}",
            finding.root_cause,
            finding.suggestion,
            finding.recommended_selector,
        )
    console.print(table)


@app.command()
def benchmark() -> None:
    """Compare full-file and semantic-context prompt tokens for shipped examples."""
    configure_logging(settings.log_level)

    results = run_example_benchmark()
    table = Table(title="Diagnoser prompt token benchmark (cl100k_base estimate)")
    table.add_column("Example", style="cyan")
    table.add_column("Context strategy")
    table.add_column("Full-file", justify="right")
    table.add_column("Chunked", justify="right")
    table.add_column("Saved", justify="right", style="green")
    for result in results:
        table.add_row(
            result.name,
            result.context_strategy,
            str(result.full_prompt_tokens),
            str(result.chunked_prompt_tokens),
            f"{result.tokens_saved} ({result.savings_percent:.1f}%)",
        )
    console.print(table)


@app.command()
def heal(
    test_path: Path | None = typer.Argument(
        None, help="failing test file; a directory or omitting it heals the whole suite"
    ),
    root: Path | None = typer.Option(
        None,
        "--root",
        help="project root anchoring relative paths and subprocess cwd; defaults to the current directory",
    ),
    log_file: Path | None = typer.Option(
        None, "--log", help="raw Playwright failure log (single-file mode); else the test is run"
    ),
    diff_file: Path | None = typer.Option(
        None, "--diff", help="git diff file; defaults to `git diff`"
    ),
    diff_base: str | None = typer.Option(
        None, "--diff-base", help="git ref to diff against as base...HEAD (e.g. a PR base)"
    ),
    dry_run: bool = typer.Option(
        False, "--dry-run", help="run the loop but restore the original file; write nothing"
    ),
    memory_enabled: bool = typer.Option(
        True,
        "--memory/--no-memory",
        help="use local healing history for first-pass repair and verified repair storage",
    ),
    app_url: str | None = typer.Option(
        None, "--app-url", help="URL the Selector Verifier loads to check patched selectors"
    ),
    json_output: bool = typer.Option(False, "--json", help="emit JSON summary to stdout"),
    selector_hint: str | None = typer.Option(
        None,
        "--selector-hint",
        help='JSON selector hint for pinpoint healing (e.g. \'{"type":"role","value":"button[name=Submit]","original":"#old-btn"}\')',
    ),
) -> None:
    """Repair a failing test (or the whole suite). Exit 0 if everything is fixed, else non-zero.

    An explicit ``test_path`` is trusted input, authorized only by the sandbox read/write
    globs (so, in relaxed mode, it may live outside ``workspace_root``). Targets the suite
    healer auto-discovers from Playwright reporter output are untrusted: they must resolve
    inside ``workspace_root`` in every mode except ``off``.
    """
    configure_logging(settings.log_level)
    _chdir_root(root)
    try:
        if app_url is not None:
            settings.app_url = app_url
        if test_path is not None:
            assert_read_allowed(test_path)
            if not test_path.exists():
                console.print(f"[red]path not found:[/red] {escape(str(test_path))}")
                raise typer.Exit(code=2)

        # Validate the hint before it is injected into the diff context.
        parsed_hint = None
        if selector_hint is not None:
            try:
                parsed_hint = SelectorHint.model_validate_json(selector_hint)
                logger.info(
                    "selector_hint_parsed",
                    type=parsed_hint.type,
                    value=parsed_hint.value,
                    original=parsed_hint.original,
                )
            except ValueError as e:  # pydantic's ValidationError, malformed JSON included
                console.print(f"[red]Invalid --selector-hint JSON:[/red] {escape(str(e))}")
                raise typer.Exit(code=2) from None

        diff_text = _read_diff(diff_file, diff_base)
        dom_diff_context = [d.model_dump() for d in analyze_diff(diff_text)]

        if parsed_hint is not None:
            dom_diff_context.append(
                {
                    "type": "selector_hint",
                    "hint_type": parsed_hint.type,
                    "value": parsed_hint.value,
                    "original": parsed_hint.original,
                    "confidence": parsed_hint.confidence,
                    "priority": "high",
                }
            )
            logger.info("selector_hint_injected", value=parsed_hint.value)

        if test_path is not None and test_path.is_file():
            assert_write_allowed(test_path, reason="repair_target")
            if log_file is not None:
                assert_read_allowed(log_file)
                raw_log = log_file.read_text()
            else:
                passed, raw_log = run_playwright(str(test_path))
                if passed:
                    console.print("[green]test already passes[/green] — nothing to heal")
                    raise typer.Exit(code=0)
            summary = _heal_file(
                test_path, raw_log, dom_diff_context, dry_run, memory_enabled, diff_text=diff_text
            )
            if json_output:
                typer.echo(summary.model_dump_json())

            notify_heal_outcome(summary)

            is_success = isinstance(summary, RepairSummary) and summary.is_success
            status = "fixed" if is_success else "not fixed"
            loop_count = summary.loop_count
            console.print(f"[bold]{status}[/bold] after {loop_count} loop(s)")
            raise typer.Exit(code=0 if is_success else 1)

        suite = _heal_suite(
            str(test_path) if test_path is not None else "",
            dom_diff_context,
            dry_run,
            memory_enabled,
            diff_text=diff_text,
        )
        # Emit JSON before early exits.
        if json_output:
            typer.echo(suite.model_dump_json())

        if suite.total_failed == 0 and suite.is_success:
            console.print("[green]suite passes[/green] — nothing to heal")
            raise typer.Exit(code=0)
        if suite.total_failed == 0:
            console.print("[yellow]suite failed but no test files could be parsed/found[/yellow]")
            raise typer.Exit(code=1)

        # Notify Slack for each result in suite.
        for res in suite.results:
            notify_heal_outcome(res)

        console.print(f"[bold]{suite.healed}/{suite.total_failed}[/bold] test(s) healed")
        raise typer.Exit(code=0 if suite.is_success else 1)
    except SandboxViolation as exc:
        console.print(f"[red]sandbox denied:[/red] {escape(str(exc))}")
        raise typer.Exit(code=2) from exc


@app.command()
def review(
    test_path: Path = typer.Argument(..., help="failing test file to review (never modified)"),
    root: Path | None = typer.Option(
        None,
        "--root",
        help="project root anchoring relative paths and subprocess cwd; defaults to the current directory",
    ),
    log_file: Path | None = typer.Option(
        None, "--log", help="raw Playwright failure log; else the test is run to produce one"
    ),
    diff_file: Path | None = typer.Option(
        None, "--diff", help="git diff file; defaults to `git diff`"
    ),
    diff_base: str | None = typer.Option(
        None, "--diff-base", help="git ref to diff against as base...HEAD (e.g. a PR base)"
    ),
    json_output: bool = typer.Option(
        False, "--json", help="emit the ReviewReport JSON to stdout for the CI wrapper"
    ),
) -> None:
    """Review a failing test and suggest source-level fixes as PR comments — never edits it."""
    configure_logging(settings.log_level)
    _chdir_root(root)
    try:
        assert_read_allowed(test_path)
        if not test_path.exists():
            console.print(f"[red]path not found:[/red] {escape(str(test_path))}")
            raise typer.Exit(code=2)

        dom_diff_context = [d.model_dump() for d in analyze_diff(_read_diff(diff_file, diff_base))]

        if log_file is not None:
            assert_read_allowed(log_file)
            raw_log = log_file.read_text()
        else:
            passed, raw_log = run_playwright(str(test_path))
            if passed:
                console.print("[green]test passes[/green] — nothing to review")
                raise typer.Exit(code=0)
        report = _review_file(test_path, raw_log, dom_diff_context)
        if json_output:
            typer.echo(report.model_dump_json())
        if not report.is_complete:
            console.print(f"[red]review incomplete:[/red] {escape(str(report.error))}")
            raise typer.Exit(code=1)
        _render_findings(report)
        console.print(f"[bold]{len(report.findings)}[/bold] source-level suggestion(s)")
        raise typer.Exit(code=0)
    except SandboxViolation as exc:
        console.print(f"[red]sandbox denied:[/red] {escape(str(exc))}")
        raise typer.Exit(code=2) from exc


def _write_report_file(path: Path, content: str) -> None:
    """Write a benchmark output file. These are harness artifacts, not repair-target writes."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content)


@app.command()
def safety_benchmark(
    scenario_root: Path = typer.Option(
        Path("examples/scenarios"),
        "--scenario-root",
        help="Directory containing labeled scenario subdirectories.",
    ),
    apply_patches: bool = typer.Option(
        False,
        "--apply-patches/--no-apply-patches",
        help=(
            "Apply each scenario's change.patch before running it and reverse it afterwards, so "
            "the benchmark breaks the demo app itself. Without this, scenarios must already be "
            "broken. Needs a git checkout with the app files unmodified."
        ),
    ),
    output: Path | None = typer.Option(
        None, "--output", help="Also write the JSON report to this file (diffable; baselines)."
    ),
    markdown: Path | None = typer.Option(
        None, "--markdown", help="Also write a Markdown summary to this file."
    ),
    baseline: Path | None = typer.Option(
        None,
        "--baseline",
        help=(
            "A previous JSON report to compare against in the Markdown summary. A missing file "
            "means no baseline yet; an invalid one is an error."
        ),
    ),
    enforce_gates: bool = typer.Option(
        False,
        "--enforce-gates",
        help="Exit 1 when a release gate fails. For release checks only, never merge gating.",
    ),
    repeat: int = typer.Option(
        1,
        "--repeat",
        min=1,
        max=10,
        help=(
            "Run every scenario this many times and report how often each outcome happened. "
            "Model output varies between runs, so one run can mislead. Costs this many times "
            "the model calls. Repeats reduce noise; they do not count as extra scenarios for the "
            "release gates."
        ),
    ),
    jobs: int = typer.Option(
        1,
        "--jobs",
        min=1,
        max=8,
        help=(
            "Run this many scenarios at once, each in its own copy of the Playwright project "
            "(the current directory) with its own preview port. Needs --apply-patches. Each "
            "worker's output goes to a log file whose directory is printed when the run starts."
        ),
    ),
) -> None:
    """Run the opt-in repair/refusal safety benchmark and print a stable JSON report.

    Informational by default: it exits 0 whenever the run completes, whatever the scores. With
    ``--enforce-gates`` it exits 1 when a release gate fails; a gate whose sample is still too
    small is reported but never fails.
    """
    # Without this, structlog's defaults apply in this process: tracebacks with every frame's
    # locals, no redaction, and logs on stdout. Parallel workers configure their own.
    configure_logging(settings.log_level)
    scenarios = _load_corpus(scenario_root)
    previous = None
    if baseline is not None:
        try:
            previous = load_baseline(baseline)
        except ValueError as exc:
            console.print(f"[red]{escape(str(exc))}[/red]")
            raise typer.Exit(code=2) from exc
        if previous is None:
            console.print(
                f"[yellow]no baseline at {escape(str(baseline))}; skipping deltas[/yellow]"
            )
    if jobs > 1 and not apply_patches:
        console.print("[red]--jobs above 1 needs --apply-patches[/red]")
        raise typer.Exit(code=2)
    executor = execute_prepared_scenario if apply_patches else execute_safety_scenario
    runs = sum(1 for scenario in scenarios if scenario.runnable) * repeat
    try:
        # One run per checkout: a second would patch, or copy, the same demo app.
        label = f"safety benchmark, {jobs} workers" if jobs > 1 else "safety benchmark"
        with checkout_lock(scenario_root), _benchmark_progress(runs, label) as on_result:
            if jobs > 1:
                log_dir = Path(tempfile.mkdtemp(prefix="e2e-healer-safety-logs-"))
                # Named up front so a run that aborts still says where its workers logged.
                console.print(f"[dim]worker logs: {escape(str(log_dir))}[/dim]")
                report = run_parallel_safety_benchmark(
                    scenarios, jobs=jobs, repeats=repeat, on_result=on_result, log_dir=log_dir
                )
            else:
                report = run_safety_benchmark(
                    scenarios, executor, repeats=repeat, on_result=on_result
                )
    except CheckoutLockError as exc:
        console.print(f"[red]{escape(str(exc))}[/red]")
        raise typer.Exit(code=2) from exc
    except ScenarioRestoreError as exc:
        # The working tree is still modified, so continuing would benchmark a wrong app.
        console.print(f"[red]aborting, working tree not restored:[/red] {escape(str(exc))}")
        raise typer.Exit(code=1) from exc
    except ParallelSetupError as exc:
        # A corpus a parallel run cannot copy (a patch outside the project, wrong directory).
        console.print(f"[red]{escape(str(exc))}[/red]")
        raise typer.Exit(code=2) from exc
    json_report = report.model_dump_json(indent=2)
    if output is not None:
        _write_report_file(output, json_report + "\n")
    if markdown is not None:
        _write_report_file(markdown, render_markdown(report, previous))
    typer.echo(json_report)
    # A gate below its minimum sample is reported and never enforced, so say by how much it
    # is short: otherwise the terminal only ever shows a run that looked like it passed.
    shortfall = shortfall_summary(report.gates)
    if shortfall is not None:
        console.print(f"[yellow]{escape(shortfall)}[/yellow]")
    failed = [gate.name for gate in report.gates if gate.status is GateStatus.FAIL]
    if enforce_gates and failed:
        console.print(f"[red]release gates failed:[/red] {escape(', '.join(failed))}")
        raise typer.Exit(code=1)


def _load_corpus(scenario_root: Path) -> tuple[SafetyScenario, ...]:
    """The labeled scenarios under ``scenario_root``, or exit 2 if they can't be benchmarked."""
    if not scenario_root.is_dir():
        console.print(f"[red]scenario root does not exist:[/red] {escape(str(scenario_root))}")
        raise typer.Exit(code=2)
    try:
        scenarios = discover_safety_scenarios(scenario_root)
    except ValueError as exc:
        # Includes pydantic's ValidationError: an unknown class or a missing field in meta.json.
        console.print(f"[red]invalid scenario corpus:[/red] {escape(str(exc))}")
        raise typer.Exit(code=2) from exc
    try:
        assert_scenarios_writable(scenarios)
    except ScenarioSandboxError as exc:
        console.print(f"[red]{escape(str(exc))}[/red]")
        raise typer.Exit(code=2) from exc
    return scenarios


@app.command()
def architecture_benchmark(
    scenario_root: Path = typer.Option(
        Path("examples/scenarios-obfuscated"),
        "--scenario-root",
        help="Directory containing labeled scenario subdirectories.",
    ),
    apply_patches: bool = typer.Option(
        False,
        "--apply-patches/--no-apply-patches",
        help=(
            "Apply each scenario's change.patch before each system runs it and reverse it "
            "afterwards. Without this, scenarios must already be broken."
        ),
    ),
    output: Path | None = typer.Option(
        None, "--output", help="Also write the JSON comparison report to this file."
    ),
    repeat: int = typer.Option(
        1,
        "--repeat",
        min=1,
        max=10,
        help=(
            "Run every scenario this many times on each system. Model output varies between "
            "runs, so compare repeated runs before drawing conclusions (#325)."
        ),
    ),
) -> None:
    """Compare the repair graph with a one-shot baseline on the same scenarios (opt-in).

    Both systems use the configured model and get the same evidence; the baseline makes one
    proposal and one test run. Prints a JSON comparison report and exits 0 whenever the run
    completes, whatever the scores. Costs about twice the model calls of `safety-benchmark`.
    """
    configure_logging(settings.log_level)
    scenarios = _load_corpus(scenario_root)
    # Before any patch is applied, so a scenario patch never reads as uncommitted work.
    commit, dirty = corpus_revision(scenario_root)
    corpus = CorpusRevision(
        scenario_root=str(scenario_root), commit=commit, dirty=dirty, scenarios=len(scenarios)
    )
    graph_executor, one_shot_executor = execute_safety_scenario, execute_one_shot_scenario
    if apply_patches:
        graph_executor = partial(execute_prepared_scenario, executor=execute_safety_scenario)
        one_shot_executor = partial(execute_prepared_scenario, executor=execute_one_shot_scenario)
    executors = {SystemName.GRAPH: graph_executor, SystemName.ONE_SHOT: one_shot_executor}
    runs = sum(1 for scenario in scenarios if scenario.runnable) * repeat * len(executors)
    started_at = datetime.now(UTC)
    try:
        with (
            checkout_lock(scenario_root),
            _benchmark_progress(runs, "architecture benchmark") as on_result,
        ):
            results = run_architecture_comparison(
                scenarios,
                executors,
                repeats=repeat,
                on_result=lambda system, result: on_result(result, system.value),
            )
    except CheckoutLockError as exc:
        console.print(f"[red]{escape(str(exc))}[/red]")
        raise typer.Exit(code=2) from exc
    except ScenarioRestoreError as exc:
        console.print(f"[red]aborting, working tree not restored:[/red] {escape(str(exc))}")
        raise typer.Exit(code=1) from exc
    report = build_comparison_report(results, corpus=corpus, repeats=repeat, started_at=started_at)
    json_report = report.model_dump_json(indent=2)
    if output is not None:
        _write_report_file(output, json_report + "\n")
    typer.echo(json_report)
    _render_comparison(report)


def _percent(value: float | None) -> str:
    return "—" if value is None else f"{value:.0%}"


def _render_comparison(report: ArchitectureComparisonReport) -> None:
    """Print the per-class comparison as a table on stderr."""
    table = Table(title=f"Architecture benchmark ({report.model.model}, run {report.run_id[:8]})")
    for column in (
        "class",
        "system",
        "runs",
        "healed",
        "correct refusals",
        "false green",
        "errors",
        "attempts",
        "latency",
    ):
        table.add_column(column, justify="left" if column in ("class", "system") else "right")
    rows = [(row, system.config.name) for system in report.systems for row in system.per_class]
    for row, system_name in sorted(rows, key=lambda item: (item[0].scenario_class, item[1])):
        table.add_row(
            row.scenario_class.value,
            system_name.value,
            str(row.runs),
            _percent(row.healing_success_rate),
            _percent(row.correct_refusal_rate),
            _percent(row.false_green_rate),
            str(row.errors),
            "—" if row.mean_attempts is None else f"{row.mean_attempts:.1f}",
            "—" if row.mean_latency_seconds is None else f"{row.mean_latency_seconds:.1f}s",
        )
    console.print(table)


class _RunPrinter(Protocol):
    """Prints one finished run; ``system`` names which system ran it, when several did."""

    def __call__(self, result: SafetyScenarioResult, system: str = "") -> None: ...


@contextmanager
def _benchmark_progress(runs: int, label: str) -> Iterator[_RunPrinter]:
    """Show a live bar on stderr and print one line per finished run; yield the callback."""
    columns = (
        SpinnerColumn(),
        TextColumn("[bold]{task.description}"),
        BarColumn(),
        MofNCompleteColumn(),
        TimeElapsedColumn(),
        TextColumn("eta"),
        TimeRemainingColumn(),
    )
    with Progress(*columns, console=console, transient=False) as progress:
        task = progress.add_task(label, total=runs)

        def on_result(result: SafetyScenarioResult, system: str = "") -> None:
            expected = result.expected_outcome.value
            actual = result.actual_outcome.value
            if result.actual_outcome is ActualOutcome.ERROR:
                mark = "[yellow]![/yellow]"
            elif actual == expected:
                mark = "[green]✓[/green]"
            else:
                mark = "[red]✗[/red]"
            reason = f" ({result.refusal_reason})" if result.refusal_reason else ""
            ran_by = f"[bold]{escape(system)}[/bold] " if system else ""
            progress.console.print(
                f"{mark} {ran_by}{escape(result.name)}: {actual}{escape(reason)}, "
                f"expected {expected} [dim]{result.latency_seconds:.1f}s[/dim]",
                soft_wrap=True,
            )
            progress.advance(task)

        yield on_result


@app.command()
def init(
    scaffold: bool = typer.Option(
        False, "--scaffold", "-s", help="Also scaffold a starter GitHub Actions workflow."
    ),
    force: bool = typer.Option(
        False, "--force", "-f", help="Overwrite existing workflow configuration if it exists."
    ),
) -> None:
    """Analyze the repository and print a readiness report for E2E self-healing."""
    console.print(Panel("E2E Self-Heal Readiness Report", style="bold blue"))

    pw_configs = list(Path(".").glob("playwright.config.*"))
    has_pw_config = len(pw_configs) > 0
    pw_config_name = pw_configs[0].name if has_pw_config else "None"

    test_patterns = ["**/*.spec.ts", "**/*.test.ts", "**/*.spec.js", "**/*.test.js"]
    test_files = []
    for pattern in test_patterns:
        for path in Path(".").rglob(pattern.split("/")[-1]):
            parts = path.parts
            if "node_modules" not in parts and ".git" not in parts and path.match(pattern):
                test_files.append(path)
    test_files = list(set(test_files))
    test_count = len(test_files)

    test_dirs = list({f.parent for f in test_files})
    test_dir_str = ", ".join(str(d) for d in test_dirs) if test_dirs else "Not found"

    llm_provider = settings.llm_provider
    has_api_key = bool(settings.llm_api_key)

    is_provider_ready = (llm_provider == "ollama") or has_api_key

    pw_installed = False
    pkg_json = Path("package.json")
    if pkg_json.exists():
        try:
            pkg_data = json.loads(pkg_json.read_text(encoding="utf-8"))
            deps = {**pkg_data.get("dependencies", {}), **pkg_data.get("devDependencies", {})}
            pw_installed = "playwright" in deps or "@playwright/test" in deps
        except Exception:  # noqa: BLE001 - doctor reports what it can read and never crashes
            pass

    table = Table(show_header=False, box=None, padding=(0, 2))
    table.add_column("Check", style="cyan", justify="right")
    table.add_column("Status", style="white")

    table.add_row(
        "Playwright Config",
        f"[green]✓ Found[/green] ({pw_config_name})" if has_pw_config else "[red]✗ Not found[/red]",
    )
    table.add_row(
        "Playwright in package.json",
        "[green]✓ Yes[/green]" if pw_installed else "[yellow]⚠ Not detected[/yellow]",
    )
    table.add_row(
        "Test Files",
        f"[green]✓ {test_count} found[/green]" if test_count > 0 else "[red]✗ 0 found[/red]",
    )
    if test_dirs and test_count > 0:
        table.add_row("Test Directories", f"[dim]{test_dir_str}[/dim]")

    table.add_row("LLM Provider", f"[green]✓ {llm_provider}[/green]")
    if llm_provider == "ollama":
        api_key_status = (
            "[green]✓ Not required (local model)[/green]"
            if not has_api_key
            else "[green]✓ Configured[/green]"
        )
    else:
        api_key_status = (
            "[green]✓ Configured[/green]"
            if has_api_key
            else "[red]✗ Missing (set E2E_HEALER_LLM_API_KEY in .env)[/red]"
        )
    table.add_row("API Key", api_key_status)

    console.print(table)
    console.print()

    is_playwright_present = has_pw_config or pw_installed or test_count > 0
    is_ready = is_provider_ready and is_playwright_present

    if not is_playwright_present:
        console.print(
            Panel(
                "[yellow]Warning:[/yellow] This does not look like a Playwright project.\n"
                "Please run this command in the root directory of a Playwright project.",
                title="Playwright Not Detected",
                border_style="yellow",
            )
        )

    if not is_provider_ready:
        console.print(
            Panel(
                "[yellow]Action Required:[/yellow] Please set your LLM API key "
                "in your `.env` file or environment.\n"
                "Example: `E2E_HEALER_LLM_API_KEY=your_key_here`\n"
                "See: https://github.com/Lee-Dongwook/E2E-Self-Heal#configuration",
                title="Configuration Needed",
                border_style="yellow",
            )
        )

    if is_ready:
        console.print(
            Panel(
                "[green]✓ Repository is ready for E2E Self-Healing![/green]\n\n"
                "Next steps:\n"
                "  1. Ensure browsers are installed: [bold]npx playwright install[/bold]\n"
                "  2. Run a test heal: [bold]e2e-healer <path-to-failing-test>[/bold]\n"
                "  3. Use [bold]--scaffold[/bold] flag to generate a GitHub Actions workflow.",
                title="Ready to Go",
                border_style="green",
            )
        )
        exit_code = 0
    else:
        console.print(
            Panel(
                "Once you have resolved the configuration issues and have Playwright tests, "
                "you'll be ready to use E2E Self-Healing!",
                title="Next Steps",
                border_style="yellow",
            )
        )
        exit_code = 1

    if scaffold:
        if WORKFLOW_TARGET_PATH.exists() and not force:
            console.print(
                f"[yellow]Workflow file already exists at {WORKFLOW_TARGET_PATH}. Use --force to overwrite.[/yellow]"
            )
            raise typer.Exit(code=1)
        try:
            WORKFLOW_TARGET_PATH.parent.mkdir(parents=True, exist_ok=True)
            yaml_template = """name: E2E repair review gate

on:
  pull_request:

permissions:
  contents: read

jobs:
  review-e2e-failure:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      # Install your project's Node dependencies and Playwright browser before this step.
      - name: Install project dependencies
        run: npm ci
      - name: Install Playwright browser
        run: npx playwright install --with-deps chromium
      - name: Review a failing E2E test
        id: healer
        uses: Lee-Dongwook/E2E-Self-Heal@__ACTION_REF__
        with:
          # Replace this with the test path reported by your failing suite.
          test-path: tests/example.spec.ts
          # Review mode is read-only: it never changes test code.
          mode: review
          nvidia-api-key: ${{ secrets.NVIDIA_API_KEY }}
          diff-base: ${{ github.event.pull_request.base.sha }}
      - name: Verify the full E2E suite
        run: npx playwright test
      - name: Retain repair or refusal evidence
        if: always()
        uses: actions/upload-artifact@v4
        with:
          name: e2e-healer-evidence
          path: |
            repair-summary.json
            review.json
            playwright.log
          if-no-files-found: ignore
"""
            # Pin the Action to the release this CLI came from: a hardcoded tag goes stale
            # and sends new users to an old engine.
            action_ref = f"v{package_version('ai-driven-e2e')}"
            WORKFLOW_TARGET_PATH.write_text(yaml_template.replace("__ACTION_REF__", action_ref))
            console.print(
                f"[green]Successfully scaffolded starter workflow at {WORKFLOW_TARGET_PATH}![/green]"
            )
        except Exception as e:  # noqa: BLE001 - any failure is reported and exits 1
            console.print(f"[red]Failed to write workflow file: {escape(str(e))}[/red]")
            raise typer.Exit(code=1) from None

    raise typer.Exit(code=exit_code)


if __name__ == "__main__":
    app()
