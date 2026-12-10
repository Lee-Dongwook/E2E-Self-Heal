import os
import time
from pathlib import Path

import pytest

import app.preprocess.aria_snapshot as aria_snapshot_module
from app.preprocess.aria_snapshot import extract_page_snapshot, read_failure_snapshot
from app.preprocess.error_log_parser import FailureIdentity
from app.sandbox import SandboxViolation


def test_extract_page_snapshot_valid():
    md = """
Some header info
# Page snapshot
```yaml
- role: heading
  name: Welcome
- role: button
  name: Click me
```
Some footer info
"""
    expected = "- role: heading\n  name: Welcome\n- role: button\n  name: Click me"
    assert extract_page_snapshot(md) == expected


@pytest.mark.parametrize(
    "markdown",
    [
        """
        Some header info
        # Page snapshot
        No code block here
        """,
        "",
        None,
    ],
    ids=["missing-code-block", "empty", "none"],
)
def test_extract_page_snapshot_missing(markdown: str | None) -> None:
    assert extract_page_snapshot(markdown) == ""


def test_read_failure_snapshot_missing_dir():
    assert read_failure_snapshot(Path("does/not/exist")) == ""


def test_read_failure_snapshot_newest_file(tmp_path):
    results_dir = tmp_path / "test-results"
    results_dir.mkdir()

    dir_a = results_dir / "test-a"
    dir_b = results_dir / "test-b"
    dir_a.mkdir()
    dir_b.mkdir()

    file_a = dir_a / "first-error-context.md"
    file_b = dir_b / "second-error-context.md"

    snapshot_a = "# Page snapshot\n```yaml\n- role: link\n  name: A\n```"
    snapshot_b = "# Page snapshot\n```yaml\n- role: link\n  name: B\n```"

    file_a.write_text(snapshot_a)
    file_b.write_text(snapshot_b)

    file_b_time = time.time() - 100
    file_a_time = time.time()
    file_b.touch()
    file_a.touch()

    os.utime(file_b, (file_b_time, file_b_time))
    os.utime(file_a, (file_a_time, file_a_time))

    assert read_failure_snapshot(results_dir) == "- role: link\n  name: A"

    file_b_time_newer = time.time() + 100
    os.utime(file_b, (file_b_time_newer, file_b_time_newer))

    assert read_failure_snapshot(results_dir) == "- role: link\n  name: B"


def test_read_failure_snapshot_sandbox_violation_on_dir(tmp_path, monkeypatch):
    results_dir = tmp_path / "test-results"
    results_dir.mkdir()

    def mock_assert_read_allowed(path):
        if path == results_dir:
            raise SandboxViolation("Sandbox denied read on results directory")

    monkeypatch.setattr(aria_snapshot_module, "assert_read_allowed", mock_assert_read_allowed)

    assert read_failure_snapshot(results_dir) == ""


def test_read_failure_snapshot_sandbox_violation_on_file(tmp_path, monkeypatch):
    results_dir = tmp_path / "test-results"
    results_dir.mkdir()
    file_a = results_dir / "error-context.md"
    file_a.write_text("# Page snapshot\n```yaml\n- role: link\n```")

    def mock_assert_read_allowed(path):
        if path == file_a:
            raise SandboxViolation("Sandbox denied read on file")

    monkeypatch.setattr(aria_snapshot_module, "assert_read_allowed", mock_assert_read_allowed)

    assert read_failure_snapshot(results_dir) == ""


def test_read_failure_snapshot_filters_by_test_path(tmp_path: Path) -> None:
    results_dir = tmp_path / "test-results"
    results_dir.mkdir()

    test_a_dir = results_dir / "spec-test-a"
    test_a_dir.mkdir()
    (test_a_dir / "error-context.md").write_text(
        "# Page snapshot\n```yaml\n- button: Submit A\n```"
    )

    test_b_dir = results_dir / "spec-test-b"
    test_b_dir.mkdir()
    (test_b_dir / "error-context.md").write_text(
        "# Page snapshot\n```yaml\n- button: Submit B\n```"
    )

    snapshot = read_failure_snapshot(results_dir, tmp_path / "tests" / "spec-test-a.ts")
    assert "Submit A" in snapshot
    assert "Submit B" not in snapshot


def test_read_failure_snapshot_no_match_returns_empty(tmp_path: Path) -> None:
    results_dir = tmp_path / "test-results"
    results_dir.mkdir()

    other_dir = results_dir / "spec-other"
    other_dir.mkdir()
    (other_dir / "error-context.md").write_text("# Page snapshot\n```yaml\n- button: Other\n```")

    snapshot = read_failure_snapshot(results_dir, tmp_path / "tests" / "spec-missing.ts")
    assert snapshot == ""


def test_read_failure_snapshot_handles_toctou(tmp_path: Path) -> None:
    results_dir = tmp_path / "test-results"
    results_dir.mkdir()

    test_dir = results_dir / "spec-test"
    test_dir.mkdir()
    context_file = test_dir / "error-context.md"
    context_file.write_text("# Page snapshot\n```yaml\n- button: Test\n```")
    context_file.unlink()

    snapshot = read_failure_snapshot(results_dir, tmp_path / "tests" / "spec-test.ts")
    assert snapshot == ""


def test_read_failure_snapshot_ambiguous_match_returns_no_snapshot(tmp_path: Path) -> None:
    # Two contexts the file could own and nothing to tell them apart: the newer one may be
    # another test's page, so none is better than a guess.
    results_dir = tmp_path / "test-results"
    results_dir.mkdir()

    dir1 = results_dir / "spec-run-1"
    dir1.mkdir()
    (dir1 / "error-context.md").write_text("# Page snapshot\n```yaml\n- button: Run 1\n```")

    dir2 = results_dir / "spec-run-2"
    dir2.mkdir()
    (dir2 / "error-context.md").write_text("# Page snapshot\n```yaml\n- button: Run 2\n```")

    assert read_failure_snapshot(results_dir, tmp_path / "tests" / "spec.ts") == ""


def test_read_failure_snapshot_matches_truncated_directory_using_location(
    tmp_path: Path,
) -> None:
    results_dir = tmp_path / "test-results"
    results_dir.mkdir()

    target_dir = results_dir / "catalog-pagination-regress-69aaf--to-the-second-catalog-page"
    target_dir.mkdir()
    (target_dir / "error-context.md").write_text(
        "# Test info\n"
        "- Name: catalog-pagination-regression/spec.ts >> advances to the second catalog page\n"
        "- Location: scenarios/catalog-pagination-regression/spec.ts:3:1\n\n"
        "# Page snapshot\n```yaml\n- button: Target\n```"
    )

    wrong_dir = results_dir / "spec-other-catalog-pagination-regress"
    wrong_dir.mkdir()
    (wrong_dir / "error-context.md").write_text(
        "# Test info\n"
        "- Name: catalog-pagination-other/spec.ts >> advances to the second catalog page\n"
        "- Location: scenarios/catalog-pagination-other/spec.ts:3:1\n\n"
        "# Page snapshot\n```yaml\n- button: Wrong test\n```"
    )

    snapshot = read_failure_snapshot(
        results_dir, Path("scenarios/catalog-pagination-regression/spec.ts")
    )
    assert "Target" in snapshot
    assert "Wrong test" not in snapshot


def _context(results_dir: Path, name: str, line: int | None, page: str) -> Path:
    directory = results_dir / f"checkout-spec.ts-{name}"
    directory.mkdir(parents=True)
    location = f"- Location: scenarios/checkout/spec.ts:{line}:1\n" if line is not None else ""
    path = directory / "error-context.md"
    path.write_text(
        f"# Test info\n- Name: checkout/spec.ts >> {name}\n{location}\n"
        f"# Page snapshot\n```yaml\n{page}\n```"
    )
    return path


AT_LINE_3 = FailureIdentity(line=3, context=None)


def test_the_first_failures_page_is_chosen_over_a_newer_one_from_the_same_spec(
    tmp_path: Path,
) -> None:
    results_dir = tmp_path / "test-results"
    first = _context(results_dir, "first-fails", 3, "- button: First page")
    _context(results_dir, "second-fails", 8, "- button: Second page")
    os.utime(first, (time.time() - 60, time.time() - 60))

    snapshot = read_failure_snapshot(results_dir, Path("scenarios/checkout/spec.ts"), AT_LINE_3)

    assert "First page" in snapshot


def test_no_snapshot_rather_than_another_tests_page(tmp_path: Path) -> None:
    results_dir = tmp_path / "test-results"
    _context(results_dir, "second-fails", 8, "- button: Second page")

    assert read_failure_snapshot(results_dir, Path("scenarios/checkout/spec.ts"), AT_LINE_3) == ""


def test_two_contexts_declared_on_the_same_line_are_no_snapshot(tmp_path: Path) -> None:
    # Two Playwright projects (or a parameterized test) share the declaration line.
    results_dir = tmp_path / "test-results"
    _context(results_dir, "first-fails-chromium", 3, "- button: Chromium page")
    _context(results_dir, "first-fails-firefox", 3, "- button: Firefox page")

    assert read_failure_snapshot(results_dir, Path("scenarios/checkout/spec.ts"), AT_LINE_3) == ""


def test_the_failures_own_attachment_is_used_exactly(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    results_dir = Path("test-results")
    _context(results_dir, "first-fails-chromium", 3, "- button: Chromium page")
    _context(results_dir, "first-fails-firefox", 3, "- button: Firefox page")
    failure = FailureIdentity(
        line=3, context="test-results/checkout-spec.ts-first-fails-firefox/error-context.md"
    )

    snapshot = read_failure_snapshot(results_dir, Path("scenarios/checkout/spec.ts"), failure)

    assert "Firefox page" in snapshot


@pytest.mark.parametrize(
    "attachment",
    ["test-results/checkout-spec.ts-gone/error-context.md", "../outside/error-context.md"],
    ids=["missing", "outside-results"],
)
def test_an_unusable_attachment_is_no_snapshot_not_a_fallback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, attachment: str
) -> None:
    monkeypatch.chdir(tmp_path)
    results_dir = Path("test-results")
    _context(results_dir, "first-fails", 3, "- button: Would match by line")
    outside = tmp_path.parent / "outside" / "error-context.md"
    outside.parent.mkdir(exist_ok=True)
    outside.write_text("# Page snapshot\n```yaml\n- button: Outside page\n```")
    failure = FailureIdentity(line=3, context=attachment)

    assert read_failure_snapshot(results_dir, Path("scenarios/checkout/spec.ts"), failure) == ""


def test_a_lone_context_that_records_no_line_is_still_used(tmp_path: Path) -> None:
    results_dir = tmp_path / "test-results"
    _context(results_dir, "first-fails", None, "- button: Only page")

    snapshot = read_failure_snapshot(results_dir, Path("scenarios/checkout/spec.ts"), AT_LINE_3)

    assert "Only page" in snapshot


def test_a_failure_with_no_identity_never_borrows_another_tests_lone_page(
    tmp_path: Path,
) -> None:
    # A reporter that prints no header and no Error Context: the one context in the file
    # may be another failing test's, so it is not paired with this failure.
    results_dir = tmp_path / "test-results"
    _context(results_dir, "second-fails", 8, "- button: Second page")
    unidentified = FailureIdentity(line=None, context=None)

    assert (
        read_failure_snapshot(results_dir, Path("scenarios/checkout/spec.ts"), unidentified) == ""
    )
