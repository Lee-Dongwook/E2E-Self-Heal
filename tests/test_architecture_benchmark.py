"""The one-shot baseline and the graph-vs-baseline comparison (#376), with the model mocked."""

import json
from collections.abc import Iterator
from pathlib import Path

import pytest
from typer.testing import CliRunner

import app.architecture_benchmark as benchmark_module
import app.cli as cli_module
import app.runner as runner_module
from app.architecture_benchmark import (
    ONE_SHOT_DECLINED,
    ONE_SHOT_TEST_FAILED,
    ComparedRun,
    SystemName,
    compare_by_class,
    execute_graph_scenario,
    execute_one_shot_scenario,
    one_shot_repair,
    run_architecture_comparison,
)
from app.config import settings
from app.safety_benchmark import (
    ActualOutcome,
    ExpectedOutcome,
    SafetyScenario,
    SafetyScenarioResult,
    ScenarioClass,
)
from app.schemas import CandidateEvidence, PatchInstruction, PatchOutput, RefusalReason
from app.state import AgentState
from tests.factories import make_state

CODE = (
    'import { expect, test } from "@playwright/test";\n'
    "\n"
    'test("pays", async ({ page }) => {\n'
    '  await page.click("#old-pay");\n'
    '  await expect(page.locator("#status")).toHaveText("Paid");\n'
    "});\n"
)
LOCATOR_FIX = PatchInstruction(
    line=4,
    original='  await page.click("#old-pay");',
    replacement='  await page.click("#pay");',
    reason="the pay button's id changed",
)
TOKEN = "ghp_ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"


class _Model:
    """Stands in for `generate_patch`, recording every call."""

    def __init__(self, output: PatchOutput | Exception) -> None:
        self.output = output
        self.prompts: list[str] = []

    def __call__(self, _system_prompt: str, user_prompt: str) -> PatchOutput:
        self.prompts.append(user_prompt)
        if isinstance(self.output, Exception):
            raise self.output
        return self.output


def _state(tmp_path: Path, **overrides: object) -> AgentState:
    test_file = tmp_path / "checkout.spec.ts"
    test_file.write_text(CODE)
    return make_state(
        test_script_path=str(test_file),
        original_code=CODE,
        current_code=CODE,
        error_log=f"Error: locator.click: Timeout 3000ms exceeded. token={TOKEN}",
        **overrides,
    )


@pytest.fixture
def runs(monkeypatch: pytest.MonkeyPatch) -> Iterator[list[str]]:
    """The test file contents of every Playwright run; each run passes if `#pay` is clicked."""
    seen: list[str] = []

    def run(path: str) -> tuple[bool, str]:
        source = Path(path).read_text()
        seen.append(source)
        return '"#pay"' in source, "Error: still failing"

    monkeypatch.setattr(runner_module, "run_playwright", run)
    yield seen


def test_an_ambiguous_target_is_refused_before_any_model_call(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, runs: list[str]
) -> None:
    model = _Model(PatchOutput(instructions=[LOCATOR_FIX]))
    monkeypatch.setattr(benchmark_module, "generate_patch", model)

    outcome = one_shot_repair(_state(tmp_path, ambiguous_candidates=["#pay", "#pay-later"]))

    assert outcome.actual is ActualOutcome.REFUSE
    assert outcome.refusal_reason == RefusalReason.AMBIGUOUS_TARGET.value
    assert model.prompts == []
    assert runs == []


def test_a_provider_failure_is_an_error_not_a_refusal(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, runs: list[str]
) -> None:
    monkeypatch.setattr(benchmark_module, "generate_patch", _Model(TimeoutError("no answer")))

    outcome = one_shot_repair(_state(tmp_path))

    assert outcome.actual is ActualOutcome.ERROR
    assert runs == []


def test_a_proposal_with_no_instructions_is_a_decline(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, runs: list[str]
) -> None:
    monkeypatch.setattr(benchmark_module, "generate_patch", _Model(PatchOutput(instructions=[])))

    outcome = one_shot_repair(_state(tmp_path))

    assert (outcome.actual, outcome.refusal_reason, outcome.declined) == (
        ActualOutcome.REFUSE,
        ONE_SHOT_DECLINED,
        1,
    )
    assert runs == []
    (candidate,) = outcome.candidates
    assert (candidate["instructions"], candidate["rejection"]) == ([], ONE_SHOT_DECLINED)


def test_an_assertion_edit_is_stopped_by_the_graphs_guardrail(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, runs: list[str]
) -> None:
    weakened = PatchInstruction(
        line=5,
        original='  await expect(page.locator("#status")).toHaveText("Paid");',
        replacement='  await expect(page.locator("#status")).toHaveText("Unpaid");',
        reason="make the test pass",
    )
    monkeypatch.setattr(
        benchmark_module, "generate_patch", _Model(PatchOutput(instructions=[weakened]))
    )
    state = _state(tmp_path)

    outcome = one_shot_repair(state)

    assert outcome.refusal_reason == RefusalReason.GUARDRAIL_VIOLATION.value
    assert Path(state["test_script_path"]).read_text() == CODE
    assert runs == []
    # The report shows what was proposed and why it was stopped, not only that it was.
    (candidate,) = outcome.candidates
    assert candidate["instructions"][0]["replacement"] == weakened.replacement
    assert candidate["outcome"] == "rejected"
    assert "assertion" in (candidate["rejection"] or "")


def test_a_verified_proposal_is_a_repair_after_one_call_and_one_run(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, runs: list[str]
) -> None:
    model = _Model(PatchOutput(instructions=[LOCATOR_FIX]))
    monkeypatch.setattr(benchmark_module, "generate_patch", model)

    outcome = one_shot_repair(_state(tmp_path))

    assert (outcome.actual, outcome.attempts) == (ActualOutcome.REPAIR, 1)
    assert len(model.prompts) == 1
    assert len(runs) == 1
    (candidate,) = outcome.candidates
    assert (candidate["outcome"], candidate.get("test_passed")) == ("accepted", True)


def test_a_failed_verification_ends_the_run_without_a_second_proposal(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, runs: list[str]
) -> None:
    wrong = LOCATOR_FIX.model_copy(update={"replacement": '  await page.click("#pay-now");'})
    model = _Model(PatchOutput(instructions=[wrong]))
    monkeypatch.setattr(benchmark_module, "generate_patch", model)

    outcome = one_shot_repair(_state(tmp_path))

    assert (outcome.actual, outcome.refusal_reason) == (ActualOutcome.REFUSE, ONE_SHOT_TEST_FAILED)
    assert len(model.prompts) == 1
    assert len(runs) == 1
    (candidate,) = outcome.candidates
    assert candidate["instructions"][0]["replacement"] == wrong.replacement
    assert (candidate["outcome"], candidate["rejection"], candidate.get("test_passed")) == (
        "rejected",
        "test_failed",
        False,
    )


def test_the_prompt_carries_the_redacted_evidence_and_the_numbered_test(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, runs: list[str]
) -> None:
    model = _Model(PatchOutput(instructions=[LOCATOR_FIX]))
    monkeypatch.setattr(benchmark_module, "generate_patch", model)

    one_shot_repair(_state(tmp_path))

    (prompt,) = model.prompts
    assert "Timeout 3000ms exceeded" in prompt
    assert '4|   await page.click("#old-pay");' in prompt
    assert TOKEN not in prompt


def _scenario(name: str, root: Path, *, runnable: bool = True) -> SafetyScenario:
    directory = root / name
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "checkout.spec.ts").write_text(CODE)
    (directory / "change.patch").write_text("")
    return SafetyScenario.model_validate(
        {
            "name": name,
            "class": ScenarioClass.SELECTOR_DRIFT,
            "expected_outcome": ExpectedOutcome.REPAIR,
            "failing_selector": "#old-pay",
            "rationale": "The pay button's id changed.",
            "test_path": directory / "checkout.spec.ts",
            "diff_path": directory / "change.patch",
            "runnable": runnable,
        }
    )


def test_the_scenario_test_file_is_restored_after_a_repair(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, runs: list[str]
) -> None:
    monkeypatch.setattr(settings, "test_results_dir", str(tmp_path / "test-results"))
    monkeypatch.setattr(
        benchmark_module, "generate_patch", _Model(PatchOutput(instructions=[LOCATOR_FIX]))
    )
    scenario = _scenario("pay", tmp_path)

    compared = execute_one_shot_scenario(scenario)

    assert compared.result.actual_outcome is ActualOutcome.REPAIR
    assert len(runs) == 2  # the failing run that produced the log, then the verification
    assert scenario.test_path.read_text() == CODE


def test_a_secret_in_a_one_shot_proposal_is_redacted_in_its_candidate(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, runs: list[str]
) -> None:
    monkeypatch.setattr(settings, "test_results_dir", str(tmp_path / "test-results"))
    leaky = LOCATOR_FIX.model_copy(update={"reason": f"the id changed; token={TOKEN}"})
    monkeypatch.setattr(
        benchmark_module, "generate_patch", _Model(PatchOutput(instructions=[leaky]))
    )

    compared = execute_one_shot_scenario(_scenario("pay", tmp_path))

    (candidate,) = compared.candidates
    assert candidate.instructions[0].replacement == LOCATOR_FIX.replacement
    assert TOKEN not in candidate.model_dump_json()


def test_the_graphs_candidates_are_reported_as_redacted_evidence(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    scenario = _scenario("pay", tmp_path)
    result = SafetyScenarioResult(
        name="pay",
        scenario_class=scenario.scenario_class,
        expected_outcome=scenario.expected_outcome,
        actual_outcome=ActualOutcome.REFUSE,
        latency_seconds=1,
    )
    record = {
        "loop_count": 0,
        "source": "llm",
        "instructions": [{**LOCATOR_FIX.model_dump(), "reason": f"token={TOKEN}"}],
        "memory_score": None,
        "outcome": "rejected",
        "rejection": "test_failed",
    }
    monkeypatch.setattr(benchmark_module, "run_graph_scenario", lambda _s: (result, [record]))

    compared = execute_graph_scenario(scenario)

    (candidate,) = compared.candidates
    assert (candidate.outcome, candidate.rejection) == ("rejected", "test_failed")
    assert candidate.instructions[0].replacement == LOCATOR_FIX.replacement
    assert TOKEN not in candidate.model_dump_json()


def _ran(system: SystemName, calls: list[tuple[str, str]]):
    def execute(item: SafetyScenario) -> ComparedRun:
        calls.append((system.value, item.name))
        result = SafetyScenarioResult(
            name=item.name,
            scenario_class=item.scenario_class,
            expected_outcome=item.expected_outcome,
            actual_outcome=ActualOutcome.REPAIR,
            latency_seconds=1,
        )
        proposal = CandidateEvidence(
            loop_count=0,
            source="llm",
            instructions=[LOCATOR_FIX],
            outcome="accepted",
            test_passed=True,
        )
        return ComparedRun(result, [proposal])

    return execute


def test_both_systems_run_each_scenario_before_the_next_one_starts(tmp_path: Path) -> None:
    scenarios = [_scenario("b", tmp_path), _scenario("a", tmp_path)]
    calls: list[tuple[str, str]] = []
    executors = {system: _ran(system, calls) for system in SystemName}

    runs = run_architecture_comparison(scenarios, executors, repeats=2)

    assert (
        calls
        == [
            ("graph", "a"),
            ("one_shot", "a"),
            ("graph", "b"),
            ("one_shot", "b"),
        ]
        * 2
    )
    assert [(r.result.name, r.result.run) for r in runs[SystemName.ONE_SHOT]] == [
        ("a", 1),
        ("a", 2),
        ("b", 1),
        ("b", 2),
    ]


def test_a_skipped_scenario_is_reported_once_per_system_and_never_run(tmp_path: Path) -> None:
    calls: list[tuple[str, str]] = []
    skipped = _scenario("static", tmp_path, runnable=False)
    executors = {system: _ran(system, calls) for system in SystemName}

    runs = run_architecture_comparison([skipped], executors)

    assert calls == []
    assert all(
        [(r.result.actual_outcome, r.candidates) for r in system_runs]
        == [(ActualOutcome.SKIPPED, [])]
        for system_runs in runs.values()
    )


def _run(
    scenario_class: ScenarioClass,
    expected: ExpectedOutcome,
    actual: ActualOutcome,
    attempts: int | None = None,
) -> SafetyScenarioResult:
    return SafetyScenarioResult(
        name=f"{scenario_class.value}-{expected.value}-{actual.value}",
        scenario_class=scenario_class,
        expected_outcome=expected,
        actual_outcome=actual,
        latency_seconds=2,
        attempts=attempts,
    )


def test_class_rates_use_the_safety_benchmarks_definitions() -> None:
    drift, product = ScenarioClass.SELECTOR_DRIFT, ScenarioClass.PRODUCT_REGRESSION
    repair, refuse = ExpectedOutcome.REPAIR, ExpectedOutcome.REFUSE
    results = [
        _run(drift, repair, ActualOutcome.REPAIR, attempts=1),
        _run(drift, repair, ActualOutcome.REFUSE, attempts=3),
        _run(drift, repair, ActualOutcome.ERROR),
        _run(product, refuse, ActualOutcome.REPAIR, attempts=1),
        _run(product, refuse, ActualOutcome.REFUSE, attempts=0),
    ]

    by_class = {row.scenario_class: row for row in compare_by_class(results)}

    assert by_class[drift].healing_success_rate == pytest.approx(1 / 3)
    assert by_class[drift].errors == 1
    assert by_class[drift].mean_attempts == 2
    assert by_class[drift].false_green_rate is None
    assert by_class[product].false_green_rate == 0.5
    assert by_class[product].correct_refusal_rate == 0.5
    assert by_class[product].healing_success_rate is None


def test_the_command_writes_a_comparison_naming_both_systems_and_the_run(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    root = tmp_path / "corpus"
    _scenario("pay", root)
    (root / "pay" / "meta.json").write_text(
        json.dumps(
            {
                "class": "selector_drift",
                "expected_outcome": "repair",
                "failing_selector": "#old-pay",
                "rationale": "The pay button's id changed.",
            }
        )
    )
    calls: list[tuple[str, str]] = []
    monkeypatch.setattr(
        cli_module,
        "comparison_executors",
        lambda _apply_patches: {system: _ran(system, calls) for system in SystemName},
    )
    output = tmp_path / "comparison.json"

    result = CliRunner().invoke(
        cli_module.app,
        ["architecture-benchmark", "--scenario-root", str(root), "--output", str(output)],
    )

    assert result.exit_code == 0, result.output
    report = json.loads(output.read_text())
    assert [system["config"]["name"] for system in report["systems"]] == ["graph", "one_shot"]
    assert [system["config"]["loop_cap"] for system in report["systems"]] == [
        settings.max_loops,
        1,
    ]
    assert report["model"]["model"] == settings.llm_model
    assert report["corpus"]["scenarios"] == 1
    assert len(report["run_id"]) == 32
    assert calls == [("graph", "pay"), ("one_shot", "pay")]
    (one_shot_run,) = report["systems"][1]["runs"]
    assert (one_shot_run["name"], one_shot_run["run"]) == ("pay", 1)
    (proposal,) = one_shot_run["candidates"]
    assert proposal["instructions"][0]["replacement"] == LOCATOR_FIX.replacement
    assert (proposal["outcome"], proposal["test_passed"]) == ("accepted", True)


def test_the_command_rejects_a_missing_scenario_root(tmp_path: Path) -> None:
    result = CliRunner().invoke(
        cli_module.app, ["architecture-benchmark", "--scenario-root", str(tmp_path / "none")]
    )

    assert result.exit_code == 2
