"""Regression tests for the Evaluation API synchronization validator.

The suite checks the validator's strict Markdown parsing, approved change
scope, upstream mirror decisions, ignored-artifact safety, and finish-run
record handling. It uses small in-memory plans and run logs so each policy can
be tested independently, plus a temporary Git repository for the ignored-file
integration check.

``validate_sync.py`` is a standalone script rather than an importable package.
The loader below therefore executes its source in a test module without writing
a ``__pycache__`` directory into the synchronization folder. Run this suite with
``pytest tests/test_validate_sync.py``.
"""

# === TEST-ORIENTED COVERAGE MAP ===
# This is the quickest guide to the validator behaviour exercised by this file.
# The indentation groups related policies; it does not represent nested tests.
# Shared builders keep the Markdown fixtures valid unless a test deliberately
# replaces one field or row with malformed input.
#
# Shared foundations
# +-- _load_validator(): load the standalone validator without cache artifacts
# +-- _evidence_log(), _attempt_section(), and _finishing_log(): Markdown fixtures
# `-- _empty_plan(), _pins(), and _validate_finishing_log(): checked model fixtures
#
# Evidence and approved scope
# +-- evidence_rows(): fixed table widths and fixed result columns
# +-- validate_approved_paths(): safe exact paths, prefixes, and overlap rejection
# `-- validate_changed_scope(): selected run records versus unrelated changes
#
# Upstream inventory and mirrors
# +-- validate_api_core_inventory(): exact pinned core-module inventory
# +-- run_validate_draft(): inventory checks happen before managed decisions
# +-- validate_exact_mirrors(): stale destinations must be deleted
# `-- one_mirror_decision(): an upstream removal becomes DELETE
#
# Ignored-artifact safety
# +-- risky_ignored_filename() and inspect_content(): path and secret classification
# `-- focused_risky_candidates(): ignored risks are found while virtualenvs are pruned
#
# Finish-run records
# +-- validate_log_evidence(): summaries and exactly one current attempt
# `-- complete_run_log(): final fields are recorded and the current attempt is closed
#
# The major `===` headings group tests by policy area. The `---` headings identify
# the smaller helpers or validator gates inside each area.

# === 1. SHARED TEST FOUNDATIONS ===
# Loads the validator and builds the smallest valid plans and Markdown records used by tests.

# --- IMPORTS ---
# Loads pytest plus the standard-library tools used by the fixtures and temporary Git check.

from __future__ import annotations

import importlib.util
import subprocess
import sys
from dataclasses import replace
from pathlib import Path
from types import ModuleType

import pytest

# --- STANDALONE VALIDATOR LOADING ---
# Executes validate_sync.py as a module while keeping its strictly managed folder unchanged.

VALIDATOR_PATH = Path(__file__).resolve().parents[1] / "scripts" / "evaluation_api_sync" / "validate_sync.py"


def _load_validator() -> ModuleType:
    """Load the standalone validator without creating a bytecode cache beside it."""

    spec = importlib.util.spec_from_file_location("evaluation_api_sync_validate_sync", VALIDATOR_PATH)
    if spec is None or spec.loader is None:  # pragma: no cover - importlib contract guard
        raise RuntimeError(f"cannot load validator from {VALIDATOR_PATH}")

    validator = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = validator
    source = VALIDATOR_PATH.read_bytes()
    exec(compile(source, str(VALIDATOR_PATH), "exec"), validator.__dict__)
    return validator


validate_sync = _load_validator()


# --- FIXED TEST VALUES AND MARKDOWN BUILDERS ---
# Produces valid evidence and run-log text that individual tests can alter in one controlled place.

UTC = "2026-07-15T12:00:00Z"
IMPLEMENTATION_SHA = "a" * 40


def _evidence_log(
    requirement_row: str = "| `F-001` | `PASS` | runner.py | unit output |",
    test_row: str = "| `T-001` | `F-001` | `PASS` | python -m pytest |",
    preserved_row: str = "| `CLI-001` | `PASS` | regression suite |",
) -> str:
    """Build the three evidence tables with one configurable data row each."""

    return f"""\
## Requirement evidence

| Requirement | Result | Changed surfaces or preservation evidence | Command, test, or artifact evidence |
| --- | --- | --- | --- |
{requirement_row}

## Acceptance-test evidence

| Test | Requirements | Result | Exact command and evidence |
| --- | --- | --- | --- |
{test_row}

## Preserved CLI behaviour

| Preserved ID | Result | Test or evidence |
| --- | --- | --- |
{preserved_row}
"""


def _attempt_section(rows: list[str] | None = None) -> str:
    """Build an Attempts section with one live attempt unless rows are supplied."""

    rows = rows or [f"| `1` | {UTC} |  | `IN PROGRESS` | Real work started. |"]
    return "\n".join(
        [
            "## Attempts",
            "",
            "| Attempt | Started, UTC | Ended, UTC | Result | Reason or next action |",
            "| --- | --- | --- | --- | --- |",
            *rows,
        ]
    )


def _finishing_log(
    *,
    attempts: list[str] | None = None,
    implementation_checkout: str = "C:/work/evaluate-material-cli",
    git_summary: str = "Implementation committed; only run-record updates remain.",
    capability_summary: str = "All planned CLI capabilities and preserved behaviours passed.",
) -> str:
    """Build a VERIFYING log with required phases and an unfinished final-validator row."""

    command_rows = []
    for phase in validate_sync.REQUIRED_COMMAND_PHASES:
        if phase == "Final validator":
            command_rows.append("|  | Finish | Final validator |  |  |")
        else:
            command_rows.append(f"| {UTC} | Verify | {phase} | `PASS (exit 0)` | Evidence for {phase}. |")

    return f"""\
# Synchronization Run Log

## Run identity

- Status: `VERIFYING`
- Implementation checkout: `{implementation_checkout}`

## Status history

| UTC timestamp | From | To | Reason or approval |
| --- | --- | --- | --- |
| {UTC} | `NOT STARTED` | `IMPLEMENTING` | Approved plan locked. |
| {UTC} | `IMPLEMENTING` | `VERIFYING` | Verification started. |

{_attempt_section(attempts)}

## Command and decision log

| UTC timestamp | Phase | Command or decision | Result and exit code | Evidence or next action |
| --- | --- | --- | --- | --- |
{chr(10).join(command_rows)}

## Managed-file results

| Planned path or scope | Planned action | Actual result | Evidence |
| --- | --- | --- | --- |

## Requirement evidence

| Requirement | Result | Changed surfaces or preservation evidence | Command, test, or artifact evidence |
| --- | --- | --- | --- |

## Acceptance-test evidence

| Test | Requirements | Result | Exact command and evidence |
| --- | --- | --- | --- |

## Preserved CLI behaviour

| Preserved ID | Result | Test or evidence |
| --- | --- | --- |

## Completion record

- CLI implementation commit: `{IMPLEMENTATION_SHA}`
- Pull request:
- Verification completed, UTC: `<RECORDED BY finish-run>`
- Final Git status summary: {git_summary}
- Final validator command and exit code: `<RECORDED BY finish-run>`
- Current CLI capability summary: {capability_summary}
- Final status: `<RECORDED BY finish-run>`
"""


# --- PLAN, PIN, AND FINISH-GATE HELPERS ---
# Creates validator data models directly and runs finish evidence without requiring a real Git commit.


def _empty_plan(*, approved_paths: tuple[tuple[str, str], ...] = ()):
    """Return a minimal valid Plan, optionally containing approved implementation paths."""

    return validate_sync.Plan(
        path=Path("PLAN.md"),
        raw=b"",
        text="",
        fields={},
        approval="Test approver",
        approval_at=UTC,
        managed=(),
        approved_paths=approved_paths,
        requirements=(),
        exceptions=(),
        tests=(),
        output_contract="Test output contract.",
    )


def _pins():
    """Return deterministic repository pins suitable for mocked Git and API-tree checks."""

    return validate_sync.RepoPins(
        api_repo=Path("api-repository"),
        api_main="a" * 40,
        cli_branch="batch-update",
        api_target="c" * 40,
        cli_base="d" * 40,
    )


def _validate_finishing_log(log_text: str, monkeypatch: pytest.MonkeyPatch):
    """Validate finish evidence while treating the fixed implementation SHA as committed."""

    gate = validate_sync.Gate("finish-run")
    monkeypatch.setattr(validate_sync, "object_is_commit", lambda *_args: True)
    validate_sync.validate_log_evidence(
        _empty_plan(),
        log_text,
        validate_sync.bullet_fields(log_text),
        set(),
        gate,
    )
    return gate


def test_validate_pins_accepts_the_named_local_cli_branch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The approved CLI base is the exact named local branch head, not origin/main."""

    plan = replace(
        _empty_plan(),
        fields={
            "Sync mode": "INITIAL_FULL_SYNC",
            "Previous completed API target": "UNKNOWN",
            "Candidate API `origin/main`, full SHA": "a" * 40,
            "Approved API target, full SHA": "a" * 40,
            "CLI base branch": "batch-update",
            "CLI base, full SHA": "c" * 40,
        },
    )

    def fake_canonical_repo(_path, _remote, _gate, label):
        return (Path("api-repository"), "a" * 40) if label == "API" else (Path.cwd(), "b" * 40)

    monkeypatch.setattr(validate_sync, "canonical_repo", fake_canonical_repo)
    monkeypatch.setattr(validate_sync, "local_branch_commit", lambda *_args: "c" * 40)
    monkeypatch.setattr(validate_sync, "object_is_commit", lambda *_args: True)
    gate = validate_sync.Gate("pins")

    pins = validate_sync.validate_pins(plan, ".", gate, require_current_main=True)

    assert gate.errors == []
    assert pins is not None
    assert pins.cli_branch == "batch-update"
    assert pins.cli_base == "c" * 40


def test_start_checkout_rejects_a_different_checked_out_branch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Matching commit ancestry cannot substitute for the approved branch name."""

    pins = _pins()

    def fake_git_text(_repo, args, _gate, _code):
        return "other-branch" if args[0] == "symbolic-ref" else pins.cli_base

    monkeypatch.setattr(validate_sync, "git_text", fake_git_text)
    monkeypatch.setattr(validate_sync, "validate_process_at_base", lambda *_args: None)
    monkeypatch.setattr(validate_sync, "changed_paths", lambda *_args: set())
    monkeypatch.setattr(validate_sync, "validate_artifacts", lambda *_args: None)
    monkeypatch.setattr(validate_sync, "validate_ignored_risks", lambda *_args: None)
    gate = validate_sync.Gate("start-run")

    validate_sync.validate_start_checkout(pins, gate)

    assert any(error.startswith("CLI_BRANCH:") for error in gate.errors)


# === 2. EVIDENCE TABLES AND APPROVED CHANGE SCOPE ===
# Proves that Markdown evidence and locked-plan path rules cannot be interpreted loosely.

# --- EVIDENCE TABLE PARSING ---
# Checks exact row widths and prevents PASS from being discovered in the wrong column.


def test_valid_evidence_rows_parse_from_their_fixed_result_columns() -> None:
    gate = validate_sync.Gate("evidence")

    evidence = validate_sync.evidence_rows(_evidence_log(), gate)

    assert gate.errors == []
    assert evidence == {
        "F-001": ("PASS", "runner.py | unit output"),
        "T-001": ("PASS", "python -m pytest"),
        "CLI-001": ("PASS", "regression suite"),
    }


@pytest.mark.parametrize(
    "replacement",
    [
        {"requirement_row": "| `F-001` | `PASS` | runner.py | output | extra |"},
        {"test_row": "| `T-001` | `F-001` | `PASS` | output | extra |"},
        {"preserved_row": "| `CLI-001` | `PASS` | regression | extra |"},
    ],
    ids=["requirement", "acceptance-test", "preserved-behaviour"],
)
def test_evidence_tables_reject_rows_with_the_wrong_width(replacement: dict[str, str]) -> None:
    gate = validate_sync.Gate("evidence")

    validate_sync.evidence_rows(_evidence_log(**replacement), gate)

    assert gate.errors


@pytest.mark.parametrize(
    "replacement",
    [
        {"requirement_row": "| `F-001` | runner.py | `PASS` | output |"},
        {"test_row": "| `T-001` | `PASS` | `F-001` | output |"},
        {"preserved_row": "| `CLI-001` | regression evidence | `PASS` |"},
    ],
    ids=["requirement", "acceptance-test", "preserved-behaviour"],
)
def test_evidence_tables_do_not_search_other_columns_for_a_result(
    replacement: dict[str, str],
) -> None:
    gate = validate_sync.Gate("evidence")

    validate_sync.evidence_rows(_evidence_log(**replacement), gate)

    assert gate.errors


# --- APPROVED PATH RULES AND CHANGED-SCOPE ENFORCEMENT ---
# Covers exact files, directory prefixes, the fixed policy ceiling, and selected run records.


def test_approved_paths_accept_safe_exact_files_and_prefixes_within_the_ceiling() -> None:
    plan = _empty_plan(
        approved_paths=(
            ("rubrics/", "F-001 mirrors the approved rubric inventory."),
            ("tests/test_cmd.py", "T-001 adapts the CLI regression tests."),
            (
                "src/evaluate_material_cli/runner.py",
                "F-002 requires approved runner integration.",
            ),
        )
    )
    gate = validate_sync.Gate("approved-paths")

    validate_sync.validate_approved_paths(plan, gate)

    assert gate.errors == []
    assert validate_sync.approved_path_matches("rubrics/english.yaml", "rubrics/") is True
    assert validate_sync.approved_path_matches("rubrics-old/english.yaml", "rubrics/") is False
    assert (
        validate_sync.approved_path_matches(
            "src/evaluate_material_cli/runner.py",
            "src/evaluate_material_cli/runner.py",
        )
        is True
    )


@pytest.mark.parametrize(
    "approved_paths",
    [
        (("tests/../secrets.txt", "F-001"),),
        ((r"tests\test_cmd.py", "F-001"),),
        (("tests/*.py", "F-001"),),
        (("/tests/test_cmd.py", "F-001"),),
        (("scripts/evaluation_api_sync/validate_sync.py", "F-001"),),
    ],
    ids=["traversal", "backslash", "glob", "absolute", "outside-ceiling"],
)
def test_approved_paths_reject_unsafe_rules_and_paths_above_the_fixed_ceiling(
    approved_paths: tuple[tuple[str, str], ...],
) -> None:
    gate = validate_sync.Gate("approved-paths")

    validate_sync.validate_approved_paths(_empty_plan(approved_paths=approved_paths), gate)

    assert gate.errors
    assert all(error.startswith("APPROVED_PATHS:") for error in gate.errors)


def test_approved_paths_reject_overlapping_exact_and_prefix_rules() -> None:
    plan = _empty_plan(
        approved_paths=(
            ("tests/", "F-001 allows adapted tests."),
            ("tests/test_cmd.py", "T-001 names the direct regression test."),
        )
    )
    gate = validate_sync.Gate("approved-paths")

    validate_sync.validate_approved_paths(plan, gate)

    assert any("overlapping approved paths" in error for error in gate.errors)


def test_changed_scope_allows_only_plan_paths_and_the_selected_run_records() -> None:
    selected_run = validate_sync.RUNS_DIR / "selected-run"
    selected_plan = validate_sync.safe_relative(selected_run / "PLAN.md")
    draft = validate_sync.safe_relative(validate_sync.DEFAULT_DRAFT_PATH)
    historical_plan = validate_sync.safe_relative(validate_sync.RUNS_DIR / "historical-run" / "PLAN.md")
    historical_log = validate_sync.safe_relative(validate_sync.RUNS_DIR / "historical-run" / "RUN_LOG.md")
    plan = _empty_plan(approved_paths=(("tests/test_cmd.py", "T-001 approves this exact test."),))
    gate = validate_sync.Gate("changed-scope")

    validate_sync.validate_changed_scope(
        {
            "tests/test_cmd.py",
            "tests/test_runner.py",
            selected_plan,
            draft,
            historical_plan,
            historical_log,
        },
        plan,
        selected_run,
        gate,
    )

    errors = "\n".join(gate.errors)
    assert "change is not approved by locked PLAN.md: tests/test_runner.py" in errors
    assert historical_plan in errors
    assert historical_log in errors
    assert selected_plan not in errors
    assert draft not in errors


# === 3. UPSTREAM INVENTORY AND EXACT MIRROR DECISIONS ===
# Checks the pinned API file set before deciding which managed CLI mirrors should change.

# --- PINNED API CORE INVENTORY AND VALIDATION ORDER ---
# Rejects missing or unexpected core modules and keeps that check ahead of managed decisions.


def test_api_core_inventory_accepts_exact_inventory_and_reports_drift(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    exact_tree = {
        path: ("100644", f"blob-{index}")
        for index, path in enumerate(sorted(validate_sync.EXPECTED_API_CORE))
    }
    calls = []

    def fake_api_tree(*args):
        calls.append(args)
        return exact_tree

    monkeypatch.setattr(validate_sync, "api_tree", fake_api_tree)
    gate = validate_sync.Gate("core-inventory")

    validate_sync.validate_api_core_inventory(_pins(), gate)

    assert gate.errors == []
    assert calls == [
        (
            Path("api-repository"),
            "c" * 40,
            "src/llm_evaluations",
            gate,
        )
    ]

    missing = min(validate_sync.EXPECTED_API_CORE)
    unexpected = "src/llm_evaluations/new_core.py"
    drifted_tree = {path: entry for path, entry in exact_tree.items() if path != missing}
    drifted_tree[unexpected] = ("100644", "new-blob")
    monkeypatch.setattr(validate_sync, "api_tree", lambda *_args: drifted_tree)
    drift_gate = validate_sync.Gate("core-inventory")

    validate_sync.validate_api_core_inventory(_pins(), drift_gate)

    errors = "\n".join(drift_gate.errors)
    assert f"pinned API core module is missing: {missing}" in errors
    assert f"unexpected pinned API core module requires review: {unexpected}" in errors


def test_validate_draft_checks_core_inventory_before_managed_decisions(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[str] = []
    monkeypatch.setattr(validate_sync, "structural_review", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(validate_sync, "resolve_draft", lambda *_args, **_kwargs: Path("draft.md"))
    monkeypatch.setattr(validate_sync, "parse_plan", lambda *_args, **_kwargs: _empty_plan())
    monkeypatch.setattr(validate_sync, "read_text", lambda *_args, **_kwargs: "")
    monkeypatch.setattr(validate_sync, "preserved_ids_from_readme", lambda *_args, **_kwargs: set())
    monkeypatch.setattr(validate_sync, "validate_plan_ids", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(validate_sync, "validate_draft_readiness", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(validate_sync, "validate_pins", lambda *_args, **_kwargs: _pins())
    monkeypatch.setattr(
        validate_sync,
        "validate_api_core_inventory",
        lambda *_args, **_kwargs: calls.append("core inventory"),
    )
    monkeypatch.setattr(
        validate_sync,
        "validate_managed_decisions",
        lambda *_args, **_kwargs: calls.append("managed decisions"),
    )

    result = validate_sync.run_validate_draft("api-repository")

    assert result == 0
    assert calls == ["core inventory", "managed decisions"]


# --- EXACT MIRROR DELETION SEMANTICS ---
# A source removed upstream is valid only when its old CLI destination is also absent.


def test_missing_upstream_mirrors_require_stale_destinations_to_be_deleted(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    source, destination = next(iter(validate_sync.MIRRORED_FILES.items()))

    def compare_blob_should_not_run(*_args):
        raise AssertionError("compare_blob should not run for a missing upstream mirror")

    monkeypatch.setattr(validate_sync, "CLI_ROOT", tmp_path)
    monkeypatch.setattr(validate_sync, "validate_api_core_inventory", lambda *_args: None)
    monkeypatch.setattr(validate_sync, "api_tree", lambda *_args: {})
    monkeypatch.setattr(validate_sync, "compare_blob", compare_blob_should_not_run)

    # Missing on both sides is already synchronized and must not call blob comparison.
    deleted_gate = validate_sync.Gate("exact-mirrors")
    validate_sync.validate_exact_mirrors(_pins(), deleted_gate)
    assert deleted_gate.errors == []

    # Reintroducing only the destination simulates a stale mirror left after upstream deletion.
    target = tmp_path / destination
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("stale mirror", encoding="utf-8")
    stale_gate = validate_sync.Gate("exact-mirrors")

    validate_sync.validate_exact_mirrors(_pins(), stale_gate)

    assert len(stale_gate.errors) == 1
    assert (
        f"CLI mirror must be deleted because the pinned API lacks {source}: {destination}"
        in stale_gate.errors[0]
    )


def test_mirror_decision_classifies_an_upstream_deletion(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    entries = iter([None, ("100644", "baseline-blob")])
    monkeypatch.setattr(validate_sync, "tree_entry", lambda *_args: next(entries))

    decision = validate_sync.one_mirror_decision(
        _pins(), "source.py", "destination.py", validate_sync.Gate("mirror")
    )

    assert decision == "DELETE"


# === 4. IGNORED ARTIFACT AND SECRET SAFETY ===
# Exercises the narrow ignored-file scan that catches risky outputs without walking large environments.

# --- RISKY PATH AND CONTENT CLASSIFICATION ---
# Separates sensitive/generated names from harmless names and still scans safe example files for secrets.


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        (".env", True),
        (".env.local", True),
        (".env.example", True),
        (".coverage", True),
        ("client-credentials.json", True),
        ("service_secret.txt", True),
        ("input.pdf", True),
        ("artifact.whl", True),
        ("README.md", False),
        ("settings.yaml", False),
        ("secretary-notes.txt", False),
        ("environment.txt", False),
    ],
)
def test_risky_ignored_filename_classifies_sensitive_and_generated_candidates(
    name: str,
    expected: bool,
) -> None:
    assert validate_sync.risky_ignored_filename(name) is expected


@pytest.mark.parametrize("name", sorted(validate_sync.SAFE_ENV_EXAMPLES))
def test_safe_env_example_names_are_allowed_but_their_content_is_still_scanned(name: str) -> None:
    placeholder_gate = validate_sync.Gate("content")
    validate_sync.inspect_content(
        f"config/{name}",
        "working tree",
        b"OPENAI_API_KEY=replace-me",
        placeholder_gate,
    )
    assert placeholder_gate.errors == []

    secret_gate = validate_sync.Gate("content")
    validate_sync.inspect_content(
        f"config/{name}",
        "working tree",
        b"OPENAI_API_KEY=" + b"sk-" + b"abcdefghijklmnopqrstuvwxyz",
        secret_gate,
    )
    assert any(error.startswith("SECRET:") for error in secret_gate.errors)
    assert not any("generated/sensitive path" in error for error in secret_gate.errors)


def test_unsafe_env_name_is_reported_as_a_sensitive_path() -> None:
    gate = validate_sync.Gate("content")

    validate_sync.inspect_content(
        "config/.env.local",
        "working tree",
        b"OPENAI_API_KEY=replace-me",
        gate,
    )

    assert any("generated/sensitive path" in error for error in gate.errors)


# --- FOCUSED GIT-IGNORED INTEGRATION CHECK ---
# Uses a real temporary Git repository to prove risky ignored paths are found and virtualenvs are pruned.


def test_focused_scan_finds_ignored_risks_and_prunes_virtual_environments(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    subprocess.run(
        ["git", "init", "--quiet", str(tmp_path)],
        check=True,
        capture_output=True,
    )
    (tmp_path / ".gitignore").write_text(".env\noutputs/\n.venv/\n", encoding="utf-8")
    (tmp_path / ".env").write_text("EXAMPLE=value\n", encoding="utf-8")
    (tmp_path / "outputs").mkdir()
    (tmp_path / "outputs" / "result.json").write_text("{}\n", encoding="utf-8")
    (tmp_path / ".venv").mkdir()
    (tmp_path / ".venv" / "secret.key").write_text("ignored environment file\n", encoding="utf-8")
    monkeypatch.setattr(validate_sync, "CLI_ROOT", tmp_path)
    gate = validate_sync.Gate("ignored-risk")

    files, directories = validate_sync.focused_risky_candidates(gate)
    ignored = validate_sync.ignored_paths(files | directories, gate)
    validate_sync.validate_ignored_risks(gate)

    assert ".env" in files
    assert "outputs" in directories
    assert ".venv/secret.key" not in files
    assert ignored == {".env", "outputs"}
    assert any(".env" in error for error in gate.errors)
    assert any("outputs" in error for error in gate.errors)
    assert not any(".venv" in error for error in gate.errors)


# === 5. FINISH-RUN EVIDENCE AND LOG COMPLETION ===
# Validates the final human evidence first, then verifies the controlled mutation that marks a run complete.

# --- COMPLETION SUMMARIES AND ATTEMPT HISTORY ---
# Requires meaningful summaries and exactly one well-formed IN PROGRESS attempt at finish time.


def test_finishing_evidence_accepts_one_current_attempt_after_valid_prior_attempts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    attempts = [
        f"| `1` | {UTC} | 2026-07-15T12:30:00Z | `STOPPED` | Retrying verification. |",
        "| `2` | 2026-07-15T12:31:00Z |  | `IN PROGRESS` | Verification resumed. |",
    ]

    gate = _validate_finishing_log(_finishing_log(attempts=attempts), monkeypatch)

    assert gate.errors == []


@pytest.mark.parametrize(
    "replacement",
    [
        {"implementation_checkout": ""},
        {"git_summary": ""},
        {"capability_summary": ""},
    ],
    ids=["implementation-checkout", "git-summary", "capability-summary"],
)
def test_finishing_evidence_requires_completion_summaries(
    replacement: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    gate = _validate_finishing_log(_finishing_log(**replacement), monkeypatch)

    assert gate.errors


@pytest.mark.parametrize(
    "attempts",
    [
        [f"| `1` | {UTC} | 2026-07-15T12:30:00Z | `STOPPED` | Awaiting retry. |"],
        [
            f"| `1` | {UTC} |  | `IN PROGRESS` | First attempt. |",
            "| `2` | 2026-07-15T12:30:00Z |  | `IN PROGRESS` | Second attempt. |",
        ],
        ["| `1` | yesterday |  | `IN PROGRESS` | Real work started. |"],
        [f"| `1` | {UTC} | 2026-07-15T12:30:00Z | `IN PROGRESS` | Inconsistent row. |"],
    ],
    ids=[
        "no-current-attempt",
        "two-current-attempts",
        "invalid-start-timestamp",
        "current-attempt-already-ended",
    ],
)
def test_finishing_evidence_requires_exactly_one_well_formed_current_attempt(
    attempts: list[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    gate = _validate_finishing_log(_finishing_log(attempts=attempts), monkeypatch)

    assert gate.errors


# --- FINAL RUN-LOG MUTATION ---
# Confirms finish-run fills final fields, records validator success, and closes only the live attempt.


def test_complete_run_log_closes_the_current_attempt_and_records_final_fields(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    attempts = [
        f"| `1` | {UTC} | 2026-07-15T12:30:00Z | `STOPPED` | Retrying verification. |",
        "| `2` | 2026-07-15T12:31:00Z |  | `IN PROGRESS` | Verification resumed. |",
    ]
    original = _finishing_log(attempts=attempts)
    run_dir = tmp_path / "scripts" / "evaluation_api_sync" / "runs" / "test-run"
    run_dir.mkdir(parents=True)
    (run_dir / "RUN_LOG.md").write_text(original, encoding="utf-8")
    monkeypatch.setattr(validate_sync, "CLI_ROOT", tmp_path)
    gate = validate_sync.Gate("finish-run")

    validate_sync.complete_run_log(run_dir, str(tmp_path / "api"), original, gate)

    assert gate.errors == []
    completed = (run_dir / "RUN_LOG.md").read_text(encoding="utf-8")

    # Completion fields become final values rather than finish-run placeholders.
    fields = validate_sync.bullet_fields(completed)
    assert validate_sync.run_log_field(fields, "status") == "COMPLETE"
    assert fields["Final status"] == "COMPLETE"
    assert validate_sync.valid_utc_timestamp(fields["Verification completed, UTC"]) is True
    assert "(exit 0)" in fields["Final validator command and exit code"]

    # The command table records exactly one successful final-validator entry.
    command_rows = [
        validate_sync.split_table_row(line)
        for line in validate_sync.section_text(completed, "## Command and decision log").splitlines()
    ]
    final_validator = [row for row in command_rows if len(row) == 5 and row[2] == "Final validator"]
    assert len(final_validator) == 1
    assert final_validator[0][3] == "PASS (exit 0)"

    # Historical attempts stay unchanged while the current one receives its end time and COMPLETE result.
    rows = [
        validate_sync.split_table_row(line)
        for line in validate_sync.section_text(completed, "## Attempts").splitlines()
    ]
    attempt_rows = [row for row in rows if row and row[0].isdigit()]
    assert len(attempt_rows) == 2
    assert attempt_rows[0][3] == "STOPPED"
    assert attempt_rows[1][0] == "2"
    assert attempt_rows[1][1] == "2026-07-15T12:31:00Z"
    assert validate_sync.valid_utc_timestamp(attempt_rows[1][2]) is True
    assert attempt_rows[1][3] == "COMPLETE"
    assert "IN PROGRESS" not in {row[3] for row in attempt_rows}
