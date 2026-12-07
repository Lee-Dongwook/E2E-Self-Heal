from pathlib import Path

import pytest

from app.preprocess.error_log_parser import (
    FailureIdentity,
    first_failure,
    first_failure_identity,
    parse_error_log,
)

SAMPLE_LOG = """
Running 1 test using 1 worker
  1) [chromium] › tests/example.spec.ts:10:15 › submit form
    Error: locator.click: Timeout 5000ms exceeded.
    Call log:
      - waiting for locator('#submit-btn')
      - waiting for element to be visible
    at tests/example.spec.ts:12:9
"""


def test_extracts_core_failure_signals() -> None:
    result = parse_error_log(SAMPLE_LOG)
    assert "Error: locator.click: Timeout 5000ms exceeded." in result
    assert "at tests/example.spec.ts:12" in result
    assert "locator('#submit-btn')" in result


def test_falls_back_to_tail_when_no_match() -> None:
    raw_log = "some unstructured output with no markers"
    assert parse_error_log(raw_log) == raw_log


@pytest.mark.parametrize("raw_log", [None, ""])
def test_returns_empty_for_missing_log(raw_log: str | None) -> None:
    assert parse_error_log(raw_log) == ""


STRICT_MODE_LOG = """
Error: locator.click: Error: strict mode violation: locator('button') resolved to 2 elements
Call log:
  - waiting for locator('button')
  - waiting for element to be visible
at tests/checkout.spec.ts:44:7
"""


def test_strict_mode_violation() -> None:
    result = parse_error_log(STRICT_MODE_LOG)
    assert "strict mode violation" in result
    assert "at tests/checkout.spec.ts:44" in result
    assert "locator('button')" in result


ASSERTION_LOG = """
Error: expect(locator).toBeVisible() failed
Locator: getByRole('heading', { name: 'Dashboard' })
Expected: visible
Received: hidden
Call log:
  - waiting for getByRole('heading', { name: 'Dashboard' })
at e2e/dashboard.spec.ts:18:5
"""


def test_assertion_failure_with_get_by_role() -> None:
    result = parse_error_log(ASSERTION_LOG)
    assert "expect(locator).toBeVisible()" in result
    assert "at e2e/dashboard.spec.ts:18" in result
    assert "Locator: getByRole('heading', { name: 'Dashboard' })" in result
    assert "Expected: visible" in result
    assert "Received: hidden" in result


TEXT_ASSERTION_LOG = """
Error: expect(locator).toHaveText() failed
Locator: getByTestId('total')
Expected string: "$42.00"
Received string: "$0.00"
at tests/cart.spec.ts:31:7
"""


def test_assertion_captures_string_variant_expected_received() -> None:
    result = parse_error_log(TEXT_ASSERTION_LOG)
    assert 'Expected string: "$42.00"' in result
    assert 'Received string: "$0.00"' in result
    assert "Locator: getByTestId('total')" in result


STRICT_MODE_CALL_LOG = """
Error: locator.click: Timeout 5000ms exceeded.
Call log:
  - waiting for locator('.item')
  - locator resolved to 3 elements
at tests/list.spec.ts:20:5
"""


def test_strict_mode_resolved_captured_from_call_log() -> None:
    result = parse_error_log(STRICT_MODE_CALL_LOG)
    assert "resolved to 3 elements" in result
    assert "at tests/list.spec.ts:20" in result


def test_strict_mode_resolved_not_duplicated_when_in_error_line() -> None:
    result = parse_error_log(STRICT_MODE_LOG)
    assert result.count("resolved to 2 elements") == 1


def test_long_received_line_is_bounded() -> None:
    long_log = "Received: " + "<div>" * 500 + "\nat tests/x.spec.ts:1:1"
    result = parse_error_log(long_log)
    received_line = next(line for line in result.splitlines() if line.startswith("Received:"))
    assert len(received_line) <= 200


# --- The first failure of a real multi-test run ----------------------------------------------

# A real `npx playwright test --reporter=list` run of one spec with two failing tests: "a times
# out" (a timed-out click) and then "b is ambiguous" (a strict-mode violation).
TWO_FAILURES = (Path(__file__).parent / "fixtures" / "playwright-two-failures.log").read_text()
_FIRST, _SECOND = TWO_FAILURES.split("  2) scenarios")
_SECOND = "  2) scenarios" + _SECOND
_TIMEOUT = (
    "TimeoutError: page.click: Timeout 2000ms exceeded.\ncall log: locator('#no-such-button')"
)
# Reporter header forms the failure scanner also reads: plain, with a project prefix, and a
# path containing a space.
_HEADER_FORMS = {
    "plain": "tests/a.spec.ts",
    "project-prefix": "[chromium] › tests/a.spec.ts",
    "space-in-path": "tests/my suite/a.spec.ts",
}


def _no_stack(header: str) -> str:
    """Two failures with no `at …` stack line, so only the headers say where each one is."""
    return (
        f"  1) {header}:3:1 › first test ───\n"
        "    Error: first\n"
        f"  2) {header}:9:1 › second test ───\n"
        "    Error: second\n"
    )


@pytest.mark.parametrize(
    ("log", "expected"),
    [
        # Playwright prints `TimeoutError:`, not `Error:`, for a timed-out action.
        (_FIRST, _TIMEOUT),
        (TWO_FAILURES, _TIMEOUT),
        (
            _SECOND + _FIRST,
            (
                "Error: locator.click: Error: strict mode violation: getByRole('button') resolved "
                "to 2 elements:\ncall log: getByRole('button')"
            ),
        ),
        # No `at …` line: the location comes from this failure's header, not the next one's.
        *[
            (_no_stack(header), f"Error: first\nat {header.split('› ')[-1]}:3")
            for header in _HEADER_FORMS.values()
        ],
    ],
    ids=[
        "timeout-alone",
        "timeout-then-strict",
        "strict-then-timeout",
        *(f"no-stack-{form}" for form in _HEADER_FORMS),
    ],
)
def test_only_the_first_failure_is_parsed(log: str, expected: str) -> None:
    assert parse_error_log(log) == expected


_STRICT_DUMP = _SECOND.split("Call log:")[0]


@pytest.mark.parametrize(
    ("log", "expected"),
    [
        ("      - waiting for locator('#email')\n", "      - waiting for locator('#email')\n"),
        *[
            (_no_stack(header), f"  1) {header}:3:1 › first test ───\n    Error: first\n")
            for header in _HEADER_FORMS.values()
        ],
        # `    1) <button …> aka …` lines look like numbered headers but belong to this failure.
        (_STRICT_DUMP, _STRICT_DUMP),
    ],
    ids=[
        "no-reason-line-is-whole",
        *(f"own-header-not-next-{form}" for form in _HEADER_FORMS),
        "strict-mode-dump-kept",
    ],
)
def test_first_failure_block(log: str, expected: str) -> None:
    assert first_failure(log) == expected


# Headers as Playwright's list reporter prints them, with and without a project prefix.
TWO_FAILURES_IN_ONE_SPEC = """
  1) scenarios/checkout/spec.ts:3:1 › first fails ──────────────

    Error: locator.click: Timeout 3000ms exceeded.

  2) scenarios/checkout/spec.ts:8:1 › second fails ─────────────

    Error: expect(locator).toBeVisible() failed
"""


@pytest.mark.parametrize(
    ("log", "expected"),
    [
        (TWO_FAILURES_IN_ONE_SPEC, FailureIdentity(line=3, context=None)),
        (
            TWO_FAILURES_IN_ONE_SPEC.replace("1) ", "1) [chromium] › "),
            FailureIdentity(line=3, context=None),
        ),
        (
            Path("tests/fixtures/playwright-two-failures.log").read_text(),
            FailureIdentity(line=3, context="test-results/zz-spec.ts-a-times-out/error-context.md"),
        ),
        (
            "Error: locator.click: Timeout 3000ms exceeded.",
            FailureIdentity(line=None, context=None),
        ),
    ],
    ids=["list-reporter", "project-prefix", "real-two-failures", "no-header"],
)
def test_first_failure_identity_is_the_first_failing_tests_own(
    log: str, expected: FailureIdentity
) -> None:
    assert first_failure_identity(log) == expected
