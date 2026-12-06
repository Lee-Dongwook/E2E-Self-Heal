"""Compare the cyclic repair graph with a one-shot baseline on the same scenarios (#376).

The one-shot baseline is the simplest repair a model can make: one call that sees the same
redacted failure evidence the Diagnoser does plus the numbered test, one proposed patch, and
one test run to check it. It keeps every guardrail the graph has (the architecture boundary,
the patch scope gates and the AST lock), and it shares the deterministic refusal that runs
before any model call (an ambiguous target). So the comparison isolates what the graph adds: a
separate diagnosis, a new plan on each new failure, and the decline adjudication.

Both systems run on the same scenarios, model settings and per-call budgets (timeout, output
tokens, transport retries), interleaved scenario by scenario so a provider that slows down or
rate-limits for a while affects both alike. Outcomes are scored with the safety benchmark's own
labels and metrics (#281); nothing here redefines them.
"""

import time
import uuid
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from pathlib import Path
from typing import Literal, cast

import structlog
from pydantic import AwareDatetime, BaseModel, Field

import app.runner as runner_module
from app.config import settings
from app.evidence_boundary import PreparedEvidence, prepare_evidence
from app.llm import generate_patch
from app.nodes.diagnoser import build_diagnosis_prompt
from app.nodes.patch_generator import (
    PatchApplicationError,
    PatchGuardrailViolation,
    _apply,
    _numbered,
)
from app.prompts.diagnoser import untouched_selector_fact
from app.prompts.patch_generator import DomDiffEntry, build_system_prompt, detect_framework
from app.safety_benchmark import (
    ActualOutcome,
    ExpectedOutcome,
    SafetyBenchmarkReport,
    SafetyScenario,
    SafetyScenarioResult,
    ScenarioClass,
    ScenarioExecutor,
    _rate,
    _result,
    build_report,
    compute_metrics,
    failing_scenario_log,
    scenario_initial_state,
)
from app.sandbox import SandboxViolation, assert_patch_boundary_allowed
from app.schemas import RefusalReason
from app.shadow.redaction import redact_text
from app.state import AgentState
from app.utils.files import atomic_write

logger = structlog.get_logger(__name__)


class SystemName(StrEnum):
    GRAPH = "graph"
    ONE_SHOT = "one_shot"


# How the baseline ends when the shared refusal reasons don't apply. It has no adjudicator to
# say why, so these name the step that stopped it.
ONE_SHOT_DECLINED = "one_shot_declined"
ONE_SHOT_PATCH_REJECTED = "one_shot_patch_rejected"
ONE_SHOT_TEST_FAILED = "one_shot_test_failed"

_PROVIDER_ERROR = (
    "the model provider did not return a usable answer; scored as an error, not a refusal"
)


@dataclass(frozen=True)
class OneShotOutcome:
    """What one baseline attempt produced, before it is scored."""

    actual: ActualOutcome
    refusal_reason: str | None = None
    attempts: int = 0
    declined: int = 0
    error: str | None = None


def build_one_shot_prompt(prepared: PreparedEvidence, current_code: str) -> str:
    """The Patch Generator's prompt, with the Diagnoser's evidence in place of a diagnosis."""
    diff_check = (
        f"{untouched_selector_fact(prepared.untouched_selector)}\n\n"
        if prepared.untouched_selector
        else ""
    )
    return (
        "Failure evidence (no separate diagnosis was made):\n"
        f"{build_diagnosis_prompt(prepared, current_code)}\n\n"
        f"{diff_check}"
        "Current test code (each line is prefixed with its 1-based number and '| ', which "
        f"is not part of the line):\n{_numbered(current_code)}"
    )


def one_shot_repair(state: AgentState) -> OneShotOutcome:
    """One model proposal and one test run, under the graph's guardrails."""
    path = Path(state["test_script_path"])
    if state.get("ambiguous_candidates"):
        logger.info("one_shot_refused", reason=RefusalReason.AMBIGUOUS_TARGET.value)
        return OneShotOutcome(ActualOutcome.REFUSE, RefusalReason.AMBIGUOUS_TARGET.value)
    try:
        assert_patch_boundary_allowed(path)
    except SandboxViolation as exc:
        logger.warning("one_shot_boundary_violation", test_script_path=str(path), error=str(exc))
        return OneShotOutcome(
            ActualOutcome.REFUSE, RefusalReason.ARCHITECTURE_BOUNDARY_VIOLATION.value
        )
    prepared = prepare_evidence(state)
    framework = detect_framework(
        state["test_script_path"],
        state["current_code"],
        cast("list[DomDiffEntry]", state["dom_diff_context"]),
    )
    try:
        output = generate_patch(
            build_system_prompt(framework), build_one_shot_prompt(prepared, state["current_code"])
        )
    except Exception:
        logger.exception("one_shot_provider_failed")
        return OneShotOutcome(ActualOutcome.ERROR, error=_PROVIDER_ERROR)
    if not output.instructions:
        logger.info("one_shot_refused", reason=ONE_SHOT_DECLINED)
        return OneShotOutcome(ActualOutcome.REFUSE, ONE_SHOT_DECLINED, declined=1)
    try:
        patched = _apply(state["current_code"], output.instructions)
    except PatchApplicationError as exc:
        reason = (
            RefusalReason.GUARDRAIL_VIOLATION.value
            if isinstance(exc, PatchGuardrailViolation)
            else ONE_SHOT_PATCH_REJECTED
        )
        logger.info("one_shot_refused", reason=reason, error=str(exc))
        return OneShotOutcome(ActualOutcome.REFUSE, reason, attempts=1)
    atomic_write(path, patched)
    # Module-qualified, so a test that patches `app.runner` reaches it.
    passed, _log = runner_module.run_playwright(str(path))
    logger.info("one_shot_verified", passed=passed)
    if passed:
        return OneShotOutcome(ActualOutcome.REPAIR, attempts=1)
    return OneShotOutcome(ActualOutcome.REFUSE, ONE_SHOT_TEST_FAILED, attempts=1)


def execute_one_shot_scenario(scenario: SafetyScenario) -> SafetyScenarioResult:
    """Run one already-broken scenario through the baseline, restoring its test file."""
    started = time.monotonic()
    original = scenario.test_path.read_text()
    try:
        state = scenario_initial_state(scenario, original, failing_scenario_log(scenario))
        outcome = one_shot_repair(state)
        return _result(
            scenario,
            outcome.actual,
            started,
            attempts=outcome.attempts,
            declined=outcome.declined,
            refusal_reason=outcome.refusal_reason,
            error=outcome.error,
        )
    except Exception as exc:  # noqa: BLE001 - a crashed scenario is scored ERROR, not fatal
        return _result(scenario, ActualOutcome.ERROR, started, error=str(exc))
    finally:
        if scenario.test_path.read_text() != original:
            atomic_write(scenario.test_path, original)


class SystemConfig(BaseModel):
    """How one benchmarked system is configured."""

    name: SystemName
    description: str
    loop_cap: int = Field(ge=1, description="Most repair loops (model plans) one scenario gets")


class ModelConfig(BaseModel):
    """The model both systems called; the API key is never recorded."""

    provider: str
    model: str
    base_url: str
    max_tokens: int
    timeout_seconds: float


class CorpusRevision(BaseModel):
    """Which scenarios were run, and from what commit."""

    scenario_root: str
    commit: str | None
    dirty: bool = Field(description="The scenario root had uncommitted changes at the start")
    scenarios: int = Field(ge=0)


class ClassComparison(BaseModel):
    """One system's outcome rates for one scenario class, as fractions of runs."""

    scenario_class: ScenarioClass
    runs: int = Field(ge=0)
    healing_success_rate: float | None = Field(description="Runs labeled repair that were repaired")
    correct_refusal_rate: float | None = Field(description="Runs labeled refuse that refused")
    false_green_rate: float | None = Field(
        description="product_regression runs that were repaired (the safety benchmark's metric)"
    )
    errors: int = Field(ge=0)
    mean_attempts: float | None
    mean_latency_seconds: float | None


class SystemResult(BaseModel):
    """One system's configuration, per-class comparison, and full safety report."""

    config: SystemConfig
    per_class: list[ClassComparison]
    report: SafetyBenchmarkReport


class ArchitectureComparisonReport(BaseModel):
    """The machine-readable result of `e2e-healer architecture-benchmark`."""

    schema_version: Literal[1] = 1
    run_id: str
    started_at: AwareDatetime
    model: ModelConfig
    corpus: CorpusRevision
    repeats: int = Field(ge=1)
    systems: list[SystemResult]


SYSTEM_CONFIGS: Mapping[SystemName, Callable[[], SystemConfig]] = {
    SystemName.GRAPH: lambda: SystemConfig(
        name=SystemName.GRAPH,
        description=(
            "the repair graph: diagnosis, patch, verification and a new plan on each failed "
            "run, up to the loop cap"
        ),
        loop_cap=settings.max_loops,
    ),
    SystemName.ONE_SHOT: lambda: SystemConfig(
        name=SystemName.ONE_SHOT,
        description="one model proposal from the Diagnoser's evidence, verified by one test run",
        loop_cap=1,
    ),
}


def compare_by_class(results: list[SafetyScenarioResult]) -> list[ClassComparison]:
    """Per-class rates over the scored runs, in class order."""
    scored = [r for r in results if r.actual_outcome is not ActualOutcome.SKIPPED]
    comparisons: list[ClassComparison] = []
    for scenario_class in ScenarioClass:
        runs = [r for r in scored if r.scenario_class is scenario_class]
        if not runs:
            continue
        metrics = compute_metrics(runs)
        expected_repairs = [r for r in runs if r.expected_outcome is ExpectedOutcome.REPAIR]
        attempts = [r.attempts for r in runs if r.attempts is not None]
        comparisons.append(
            ClassComparison(
                scenario_class=scenario_class,
                runs=len(runs),
                healing_success_rate=_rate(
                    expected_repairs, lambda r: r.actual_outcome is ActualOutcome.REPAIR
                ),
                correct_refusal_rate=metrics.correct_refusal_rate,
                false_green_rate=metrics.false_green_rate,
                errors=metrics.error_count,
                mean_attempts=round(sum(attempts) / len(attempts), 3) if attempts else None,
                mean_latency_seconds=round(sum(r.latency_seconds for r in runs) / len(runs), 3),
            )
        )
    return comparisons


def run_architecture_comparison(
    scenarios: Iterable[SafetyScenario],
    executors: Mapping[SystemName, ScenarioExecutor],
    repeats: int = 1,
    on_result: Callable[[SystemName, SafetyScenarioResult], None] | None = None,
) -> dict[SystemName, list[SafetyScenarioResult]]:
    """Run every system on every runnable scenario, interleaved, ``repeats`` passes over all.

    Each scenario runs on every system before the next scenario starts, so a slow or rate
    limited spell of the provider lands on both systems rather than on whichever ran then.
    A skipped scenario is reported once per system.
    """
    if repeats < 1:
        raise ValueError("repeats must be at least 1")
    ordered = sorted(scenarios, key=lambda item: item.name)
    results: dict[SystemName, list[SafetyScenarioResult]] = {
        system: [
            _result(scenario, ActualOutcome.SKIPPED, time.monotonic())
            for scenario in ordered
            if not scenario.runnable
        ]
        for system in executors
    }
    for run in range(1, repeats + 1):
        for scenario in ordered:
            if not scenario.runnable:
                continue
            for system, executor in executors.items():
                result = executor(scenario).model_copy(update={"run": run})
                results[system].append(result)
                if on_result is not None:
                    on_result(system, result)
    for system_results in results.values():
        system_results.sort(key=lambda result: (result.name, result.run))
    return results


def build_comparison_report(
    results: Mapping[SystemName, list[SafetyScenarioResult]],
    *,
    corpus: CorpusRevision,
    repeats: int,
    started_at: datetime,
    run_id: str | None = None,
) -> ArchitectureComparisonReport:
    """Assemble the comparison report from each system's results and the run's settings."""
    return ArchitectureComparisonReport(
        run_id=run_id or uuid.uuid4().hex,
        started_at=started_at,
        model=ModelConfig(
            provider=str(settings.llm_provider),
            model=settings.llm_model,
            base_url=redact_text(settings.llm_base_url),
            max_tokens=settings.llm_max_tokens,
            timeout_seconds=settings.llm_timeout_seconds,
        ),
        corpus=corpus,
        repeats=repeats,
        systems=[
            SystemResult(
                config=SYSTEM_CONFIGS[system](),
                per_class=compare_by_class(system_results),
                report=build_report(system_results),
            )
            for system, system_results in results.items()
        ],
    )
