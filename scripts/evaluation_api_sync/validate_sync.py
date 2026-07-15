#!/usr/bin/env python3
"""Safety gates for a reusable Evaluation API -> CLI synchronization.

The process has two deliberately different phases:

* ``review`` and ``validate-draft`` only read files.
* ``start-run`` creates records and locks a plan when real work begins.
* ``check-run`` is read-only.
* A successful ``finish-run`` records its result and closes the run.

The validator uses only the Python standard library.  It is intentionally
strict about repositories, commit pins, mirrored files, changed paths, and
evidence, while leaving explanatory prose to humans.
"""

# === COMMAND-ORIENTED FUNCTION MAP ===
# This is the quickest guide to which important functions each command uses.
# All functions are defined at module level; the indentation below shows who
# calls whom, not Python functions physically defined inside other functions.
# Small parsing, formatting, Git, and error-reporting helpers sit underneath
# these named functions and are grouped in the shared sections below.
#
# main()
# +-- "review": run_review()
# |   `-- structural_review()
# |
# +-- "validate-draft": run_validate_draft()
# |   +-- structural_review()
# |   +-- resolve_draft()
# |   +-- parse_plan() and validate_plan_ids()
# |   +-- validate_draft_readiness() (including approved paths)
# |   +-- validate_pins()
# |   +-- validate_api_core_inventory()
# |   `-- validate_managed_decisions()
# |
# +-- "start-run": run_start()
# |   +-- the validation functions listed for validate-draft, with approval required
# |   +-- validate_start_checkout()
# |   +-- acquire_start_lock() and active_run_directories()
# |   +-- create_run()
# |   |   +-- validate_run_log_template()
# |   |   +-- populate_evidence_rows()
# |   |   `-- write PLAN.md, PLAN.sha256, and RUN_LOG.md
# |   `-- release_start_lock()
# |
# +-- "check-run": run_check()
# |   `-- check_run_common()
# |       +-- resolve_run_dir() and validate_run_records()
# |       +-- validate_draft_readiness()
# |       +-- validate_pins() and validate_managed_decisions()
# |       +-- validate_progress_checkout()
# |       +-- changed_paths() and validate_changed_scope()
# |       +-- validate_artifacts() and validate_ignored_risks()
# |       `-- validate_exact_mirrors()
# |
# `-- "finish-run": run_finish()
#     +-- check_run_common() (all check-run gates above)
#     +-- validate_log_evidence() and validate_finish_attempts()
#     +-- validate_finish_checkout()
#     `-- complete_run_log() (closes the attempt after every gate passes)
#
# The major `===` headings group the file by lifecycle task. The existing
# `---` headings are the smaller functional groups inside each major section.

# === 1. SHARED FOUNDATIONS AND UTILITIES ===
# Used by every command: imports, fixed policy, data models, and Markdown parsing.

# --- IMPORTS ---
# Loads the Python standard-library tools used by this validator.

from __future__ import annotations

import argparse
import hashlib
import os
import re
import shutil
import subprocess
import sys
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Iterable, Sequence


# --- PATHS, POLICIES, AND VALIDATION CONSTANTS ---
# Defines the expected folders, trusted repositories, allowed values, and safety limits.

SCRIPT_PATH = Path(__file__).resolve()
SYNC_DIR = SCRIPT_PATH.parent
CLI_ROOT = SYNC_DIR.parents[1]

README_PATH = SYNC_DIR / "README.md"
FEATURES_DIR = SYNC_DIR / "batch_feature_updates"
TEMPLATE_PATH = FEATURES_DIR / "BATCH_FEATURES_TEMPLATE.md"
DEFAULT_DRAFT_PATH = FEATURES_DIR / "BATCH_FEATURES_DRAFT.md"
RUNS_DIR = SYNC_DIR / "runs"
RUN_LOG_TEMPLATE_PATH = RUNS_DIR / "RUN_LOG_TEMPLATE.md"
VALIDATOR_TEST_PATH = CLI_ROOT / "tests" / "test_validate_sync.py"

EXPECTED_REUSABLE_FILES = {
    README_PATH,
    SCRIPT_PATH,
    TEMPLATE_PATH,
    RUN_LOG_TEMPLATE_PATH,
    VALIDATOR_TEST_PATH,
}
RUN_RECORD_FILES = {"PLAN.md", "PLAN.sha256", "RUN_LOG.md"}

EXPECTED_API_REMOTE = "github.com/fab-inc/evaluation-api"
EXPECTED_CLI_REMOTE = "github.com/ai-for-education/evaluate-material-cli"

MIRRORED_FILES = {
    "src/llm_evaluations/base_scorer.py": "src/evaluate_material_cli/base_scorer.py",
    "src/llm_evaluations/criteria.py": "src/evaluate_material_cli/criteria.py",
    "src/llm_evaluations/score_calculator.py": "src/evaluate_material_cli/score_calculator.py",
    "custom_models.yaml": "custom_models.yaml",
    "supported_models.yaml": "supported_models.yaml",
}
EXPECTED_API_CORE = {
    "src/llm_evaluations/__init__.py",
    *(path for path in MIRRORED_FILES if path.startswith("src/llm_evaluations/")),
}
EXPECTED_MANAGED_SCOPES = {
    "rubrics/",
    *MIRRORED_FILES,
    "applicable upstream core tests and fixtures",
    "`cmd.py`, `runner.py`, packaging, CLI tests, and README",
}

REQUIRED_PLAN_HEADINGS = (
    "## Run identity",
    "## 1. Managed-file review",
    "### Approved implementation paths",
    "## 2. Requirements",
    "## 3. Preserved-behaviour exceptions",
    "## 4. Output, identity, resume, and outcome contract",
    "## 5. Acceptance tests",
)
REQUIREMENT_ID_RE = re.compile(r"(?:F|D)-\d{3}\Z")
TEST_ID_RE = re.compile(r"T-\d{3}\Z")
PRESERVED_ID_RE = re.compile(r"(?:CLI|BATCH|RESULT|CONFIG)-\d{3}\Z")
FULL_SHA_RE = re.compile(r"[0-9a-fA-F]{40}\Z")
SHA256_RE = re.compile(r"[0-9a-fA-F]{64}\Z")
CHECKBOX_RE = re.compile(r"\[(?P<mark>[ xX])\]\Z")
UNRESOLVED_RE = re.compile(
    r"(?:<\s*(?:RESULT|ACTION|DISPOSITION|FULL[- ]?SHA|SOURCE|COMMANDS)[^>]*>)"
    r"|(?-i:<[A-Z][A-Z0-9 ,/_-]*>)"
    r"|\b(?:PENDING|TODO|TBD)\b|\bTO\s+RESOLVE\b",
    re.IGNORECASE,
)

ALLOWED_DISPOSITIONS = {
    "TO ADD",
    "ALREADY SUPPORTED",
    "DEFERRED",
    "OUT OF SCOPE",
}
ALLOWED_MIRROR_RESULTS = {"MATCHES", "ADD", "REPLACE", "DELETE", "MIXED"}
ALLOWED_RUN_STATUSES = {
    "IMPLEMENTING",
    "VERIFYING",
    "STOPPED",
    "COMPLETE",
    "SUPERSEDED",
}
ACTIVE_RUN_STATUSES = {"IMPLEMENTING", "VERIFYING"}
PASS_RESULTS = {"PASS", "PASSED", "DONE", "COMPLETE", "COMPLETED"}
NOT_APPLICABLE_RESULTS = {"NOT APPLICABLE", "N/A", "DEFERRED", "OUT OF SCOPE"}
REQUIRED_COMMAND_PHASES = (
    "Plan checksum verified",
    "Trusted remotes and pinned SHAs verified",
    "Full starting Git status recorded",
    "Managed-file dry-run",
    "Mirror applied",
    "Exact mirror and inventory checks",
    "Semantic checks",
    "Direct upstream-core tests",
    "CLI tests",
    "Acceptance tests",
    "Installed-wheel checks outside checkout",
    "Docker checks",
    "Full Git, generated-file, large-file, and secret review",
    "Final validator",
)

RUN_LOG_FIELD_NAMES = {
    "plan_hash": ("Plan SHA-256",),
    "api_target": ("Approved API target, full SHA",),
    "cli_branch": ("CLI base branch",),
    "cli_base": ("CLI base, full SHA",),
    "status": ("Status",),
    "implementation_commit": ("CLI implementation commit",),
}

IMPLEMENTATION_ALLOWED_PREFIXES = (
    "rubrics/",
    "tests/",
)
IMPLEMENTATION_ALLOWED_FILES = {
    "README.md",
    "MANIFEST.in",
    "pyproject.toml",
    "uv.lock",
    "Dockerfile",
    "custom_models.yaml",
    "supported_models.yaml",
    "src/evaluate_material_cli/__init__.py",
    "src/evaluate_material_cli/base_scorer.py",
    "src/evaluate_material_cli/cmd.py",
    "src/evaluate_material_cli/criteria.py",
    "src/evaluate_material_cli/runner.py",
    "src/evaluate_material_cli/score_calculator.py",
}

UNSAFE_SUFFIXES = {
    ".pdf",
    ".pem",
    ".key",
    ".p12",
    ".pfx",
    ".pyc",
    ".tmp",
    ".temp",
    ".bak",
    ".swp",
    ".exe",
    ".dll",
    ".so",
    ".dylib",
    ".bin",
    ".zip",
    ".tar",
    ".gz",
    ".whl",
}
UNSAFE_PARTS = {
    "__pycache__",
    ".pytest_cache",
    "htmlcov",
    "node_modules",
    "outputs",
    "dist",
    "build",
    ".env",
    "credentials",
}
UNSAFE_NAMES = {".coverage", ".ds_store"}
ROUTINE_IGNORED_DIRECTORIES = {
    ".git",
    ".venv",
    "venv",
    "env",
    "__pypackages__",
    "node_modules",
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    ".tox",
    ".nox",
    ".hypothesis",
}
RISKY_IGNORED_DIRECTORIES = {"outputs", "dist", "build", "credentials", "secrets"}
SAFE_ENV_EXAMPLES = {".env.example", ".env.sample", ".env.template"}
MAX_CHANGED_FILE_SIZE = 1_000_000
SECRET_PATTERNS = (
    ("private key", re.compile(rb"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----")),
    ("GitHub token", re.compile(rb"gh[pousr]_[A-Za-z0-9]{20,}")),
    ("OpenAI-style token", re.compile(rb"sk-[A-Za-z0-9_-]{20,}")),
    ("AWS access key", re.compile(rb"AKIA[0-9A-Z]{16}")),
)


# --- VALIDATION MODELS AND ERROR GATE ---
# Holds parsed plan/repository information and collects clear PASS or FAIL messages.


@dataclass
class Gate:
    """Collect every failure so one run gives a useful correction list."""

    stage: str
    errors: list[str] = field(default_factory=list)

    def error(self, code: str, message: str) -> None:
        self.errors.append(f"{code}: {message}")

    def require(self, condition: bool, code: str, message: str) -> bool:
        if not condition:
            self.error(code, message)
            return False
        return True

    def finish(self) -> int:
        if self.errors:
            print(f"FAIL: {self.stage} ({len(self.errors)} error(s))", file=sys.stderr)
            for message in self.errors:
                print(f"  ERROR {message}", file=sys.stderr)
            return 1
        print(f"PASS: {self.stage}")
        return 0


@dataclass(frozen=True)
class Plan:
    path: Path
    raw: bytes
    text: str
    fields: dict[str, str]
    approval: str
    approval_at: str
    managed: tuple[tuple[str, ...], ...]
    approved_paths: tuple[tuple[str, ...], ...]
    requirements: tuple[tuple[str, ...], ...]
    exceptions: tuple[tuple[str, ...], ...]
    tests: tuple[tuple[str, ...], ...]
    output_contract: str

    @property
    def requirement_ids(self) -> set[str]:
        return {row[1] for row in self.requirements if REQUIREMENT_ID_RE.fullmatch(row[1])}

    @property
    def test_ids(self) -> set[str]:
        return {row[1] for row in self.tests if TEST_ID_RE.fullmatch(row[1])}


@dataclass(frozen=True)
class RepoPins:
    api_repo: Path
    api_main: str
    cli_branch: str
    api_target: str
    cli_base: str


# --- MARKDOWN PARSING AND PLAN LOADING ---
# Reads human-written Markdown fields and tables and turns them into checked plan data.


def strip_markdown(value: str) -> str:
    value = value.strip()
    changed = True
    while changed and len(value) >= 2:
        changed = False
        for left, right in (("`", "`"), ("**", "**"), ("__", "__")):
            if value.startswith(left) and value.endswith(right):
                value = value[len(left) : -len(right)].strip()
                changed = True
    return value


def split_table_row(line: str) -> list[str]:
    """Split a Markdown table row without treating escaped pipes as columns."""

    line = line.strip()
    if not line.startswith("|"):
        return []
    body = line[1:-1] if line.endswith("|") else line[1:]
    cells: list[str] = []
    current: list[str] = []
    escaped = False
    for char in body:
        if escaped:
            current.append(char)
            escaped = False
        elif char == "\\":
            current.append(char)
            escaped = True
        elif char == "|":
            cells.append(strip_markdown("".join(current)))
            current = []
        else:
            current.append(char)
    cells.append(strip_markdown("".join(current)))
    return cells


def is_separator_row(cells: Sequence[str]) -> bool:
    return bool(cells) and all(re.fullmatch(r":?-{3,}:?", cell.replace(" ", "")) for cell in cells)


def section_text(text: str, heading: str) -> str:
    lines = text.splitlines()
    starts = [i for i, line in enumerate(lines) if line.strip() == heading]
    if len(starts) != 1:
        return ""
    start = starts[0] + 1
    level = len(heading) - len(heading.lstrip("#"))
    for index in range(start, len(lines)):
        match = re.match(r"^(#{1,6})\s+", lines[index])
        if match and len(match.group(1)) <= level:
            return "\n".join(lines[start:index]).strip()
    return "\n".join(lines[start:]).strip()


def bullet_fields(text: str, heading: str | None = None) -> dict[str, str]:
    source = section_text(text, heading) if heading else text
    fields: dict[str, str] = {}
    for line in source.splitlines():
        match = re.match(r"^- ([^:]+):\s*(.*)$", line)
        if match:
            fields[strip_markdown(match.group(1))] = strip_markdown(match.group(2))
    return fields


def table_rows(text: str, heading: str, widths: int | set[int]) -> tuple[tuple[str, ...], ...]:
    allowed_widths = {widths} if isinstance(widths, int) else widths
    rows: list[tuple[str, ...]] = []
    for line in section_text(text, heading).splitlines():
        cells = split_table_row(line)
        if len(cells) not in allowed_widths or is_separator_row(cells):
            continue
        lowered = {cell.lower() for cell in cells}
        if (
            cells[0].lower()
            in {
                "done",
                "planned",
                "path or scope",
                "repository-root path or prefix",
                "id",
            }
            or "id" in lowered
        ):
            continue
        rows.append(tuple(cells))
    return tuple(rows)


def all_table_rows(text: str) -> tuple[tuple[str, ...], ...]:
    rows: list[tuple[str, ...]] = []
    for line in text.splitlines():
        cells = split_table_row(line)
        if cells and not is_separator_row(cells):
            rows.append(tuple(cells))
    return tuple(rows)


def duplicates(values: Iterable[str]) -> set[str]:
    seen: set[str] = set()
    repeated: set[str] = set()
    for value in values:
        if value in seen:
            repeated.add(value)
        seen.add(value)
    return repeated


def read_text(path: Path, gate: Gate, code: str = "FILE") -> str | None:
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as exc:
        gate.error(code, f"cannot read {path}: {exc}")
        return None


def approval_from(text: str, path: Path, gate: Gate) -> str:
    matches = re.findall(r"^Approved for execution by:[ \t]*(.*)$", text, flags=re.MULTILINE)
    if len(matches) != 1:
        gate.error(
            "APPROVAL",
            f"{path} must contain exactly one 'Approved for execution by:' line; found {len(matches)}",
        )
        return ""
    return strip_markdown(matches[0])


def approval_time_from(text: str, path: Path, gate: Gate) -> str:
    matches = re.findall(r"^Approved at, UTC:[ \t]*(.*)$", text, flags=re.MULTILINE)
    if len(matches) != 1:
        gate.error(
            "APPROVAL",
            f"{path} must contain exactly one 'Approved at, UTC:' line; found {len(matches)}",
        )
        return ""
    return strip_markdown(matches[0])


def valid_utc_timestamp(value: str) -> bool:
    try:
        datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ")
    except ValueError:
        return False
    return True


def validate_table_shape(text: str, heading: str, widths: set[int], path: Path, gate: Gate) -> None:
    for number, line in enumerate(section_text(text, heading).splitlines(), start=1):
        if re.match(r"^#{1,6}\s+", line):
            break
        if not line.lstrip().startswith("|"):
            continue
        cells = split_table_row(line)
        if len(cells) not in widths:
            gate.error(
                "PLAN_SCHEMA",
                f"{path}: malformed row {number} below {heading!r}; "
                f"expected {sorted(widths)} cells, found {len(cells)}",
            )


def parse_plan(path: Path, gate: Gate) -> Plan | None:
    try:
        raw = path.read_bytes()
        text = raw.decode("utf-8")
    except (OSError, UnicodeError) as exc:
        gate.error("PLAN", f"cannot read {path}: {exc}")
        return None

    for heading in REQUIRED_PLAN_HEADINGS:
        count = len(re.findall(rf"^{re.escape(heading)}\s*$", text, re.MULTILINE))
        if count != 1:
            gate.error("PLAN_SCHEMA", f"{path}: expected one {heading!r} heading; found {count}")
    for heading, widths in (
        ("## 1. Managed-file review", {3}),
        ("### Approved implementation paths", {2}),
        ("## 2. Requirements", {4, 5}),
        ("## 3. Preserved-behaviour exceptions", {3, 4}),
        ("## 5. Acceptance tests", {3, 5}),
    ):
        validate_table_shape(text, heading, widths, path, gate)

    requirements = tuple(
        row if len(row) == 5 else ("[ ]", *row) for row in table_rows(text, "## 2. Requirements", {4, 5})
    )
    exceptions = tuple(
        row if len(row) == 4 else ("[ ]", *row)
        for row in table_rows(text, "## 3. Preserved-behaviour exceptions", {3, 4})
    )
    tests = tuple(
        row if len(row) == 5 else ("[ ]", row[0], row[1], row[2], "")
        for row in table_rows(text, "## 5. Acceptance tests", {3, 5})
    )

    return Plan(
        path=path,
        raw=raw,
        text=text,
        fields=bullet_fields(text, "## Run identity"),
        approval=approval_from(text, path, gate),
        approval_at=approval_time_from(text, path, gate),
        managed=table_rows(text, "## 1. Managed-file review", 3),
        approved_paths=table_rows(text, "### Approved implementation paths", 2),
        requirements=requirements,
        exceptions=exceptions,
        tests=tests,
        output_contract=section_text(text, "## 4. Output, identity, resume, and outcome contract"),
    )


def validate_plan_ids(plan: Plan, preserved_ids: set[str], gate: Gate) -> None:
    requirement_ids = [row[1] for row in plan.requirements]
    test_ids = [row[1] for row in plan.tests]

    for value in requirement_ids:
        gate.require(
            bool(REQUIREMENT_ID_RE.fullmatch(value)),
            "REQUIREMENT_ID",
            f"{plan.path}: invalid requirement ID {value!r}",
        )
    for value in test_ids:
        gate.require(
            bool(TEST_ID_RE.fullmatch(value)),
            "TEST_ID",
            f"{plan.path}: invalid acceptance-test ID {value!r}",
        )
    for value in sorted(duplicates(requirement_ids)):
        gate.error("REQUIREMENT_ID", f"{plan.path}: duplicate requirement {value}")
    for value in sorted(duplicates(test_ids)):
        gate.error("TEST_ID", f"{plan.path}: duplicate acceptance test {value}")

    defined_requirements = set(requirement_ids)
    referenced_requirements: set[str] = set()
    for row in plan.tests:
        referenced_requirements.update(match.group(0) for match in re.finditer(r"(?:F|D)-\d{3}", row[2]))
    for value in sorted(defined_requirements - referenced_requirements):
        gate.error("TEST_COVERAGE", f"requirement {value} has no acceptance test")
    for value in sorted(referenced_requirements - defined_requirements):
        gate.error("TEST_COVERAGE", f"acceptance test references undefined {value}")

    defined_tests = set(test_ids)
    exception_ids: list[str] = []
    for row in plan.exceptions:
        if not checkbox_blank(row[0]):
            gate.error("PRESERVED_ID", f"locked plan exception checkbox for {row[1]} must stay blank")
        preserved = row[1]
        if preserved == "NONE":
            if unresolved(row[2]) or unresolved(row[3]):
                gate.error("PRESERVED_ID", "NONE preservation row is incomplete")
            continue
        exception_ids.append(preserved)
        if preserved not in preserved_ids:
            gate.error("PRESERVED_ID", f"plan references undefined preserved ID {preserved}")
        if unresolved(row[2]):
            gate.error("PRESERVED_ID", f"preservation exception {preserved} has no explanation")
        replacement_tests = re.findall(r"T-\d{3}", row[3])
        if not replacement_tests:
            gate.error(
                "PRESERVED_ID",
                f"preservation exception {preserved} must name a replacement/removal test",
            )
        for test_id in replacement_tests:
            if test_id not in defined_tests:
                gate.error(
                    "TEST_COVERAGE",
                    f"preserved-behaviour exception references undefined {test_id}",
                )
    if "NONE" in {row[1] for row in plan.exceptions} and exception_ids:
        gate.error("PRESERVED_ID", "NONE cannot appear with specific preservation exceptions")
    for value in sorted(duplicates(exception_ids)):
        gate.error("PRESERVED_ID", f"duplicate preservation exception {value}")


def preserved_ids_from_readme(text: str, gate: Gate) -> set[str]:
    values: list[str] = []
    for row in all_table_rows(text):
        if row and PRESERVED_ID_RE.fullmatch(row[0]):
            values.append(row[0])
    for value in sorted(duplicates(values)):
        gate.error("PRESERVED_ID", f"README defines preserved ID {value} more than once")
    gate.require(bool(values), "PRESERVED_ID", "README defines no preserved-behaviour IDs")
    return set(values)


# === 2. REVIEW AND DRAFT READINESS ===
# Used directly by review and validate-draft, then reused by later lifecycle gates.

# --- STRUCTURAL AND RUN-FILE INTEGRITY CHECKS ---
# Checks that the lean folder layout is correct and that started-run plans are unchanged.


def safe_relative(path: Path) -> str:
    return path.relative_to(CLI_ROOT).as_posix()


def validate_run_folder_shape(run_dir: Path, gate: Gate) -> None:
    if run_dir.is_symlink():
        gate.error("RUN_FOLDER", f"run directory may not be a symlink: {run_dir}")
        return
    names = {path.name for path in run_dir.iterdir()} if run_dir.is_dir() else set()
    if names != RUN_RECORD_FILES:
        gate.error(
            "RUN_FOLDER",
            f"{run_dir} must contain exactly {sorted(RUN_RECORD_FILES)}; found {sorted(names)}",
        )
    for path in run_dir.iterdir() if run_dir.is_dir() else ():
        if path.is_symlink() or not path.is_file():
            gate.error("RUN_FOLDER", f"run record must be a regular file: {path}")


def read_sidecar(path: Path, gate: Gate) -> str | None:
    text = read_text(path, gate, "PLAN_HASH")
    if text is None:
        return None
    match = re.fullmatch(r"([0-9a-fA-F]{64})  PLAN\.md\r?\n?", text)
    if not match:
        gate.error("PLAN_HASH", f"invalid sidecar format in {path}")
        return None
    return match.group(1).lower()


def validate_run_hash(run_dir: Path, gate: Gate) -> str | None:
    plan_path = run_dir / "PLAN.md"
    try:
        actual = hashlib.sha256(plan_path.read_bytes()).hexdigest()
    except OSError as exc:
        gate.error("PLAN_HASH", f"cannot hash {plan_path}: {exc}")
        return None
    recorded = read_sidecar(run_dir / "PLAN.sha256", gate)
    if recorded is not None:
        gate.require(
            recorded == actual,
            "PLAN_HASH",
            f"locked PLAN.md changed: expected {recorded}, found {actual}",
        )
    return actual


def structural_review(gate: Gate) -> None:
    for path in sorted(EXPECTED_REUSABLE_FILES):
        gate.require(path.is_file(), "STRUCTURE", f"missing {safe_relative(path)}")
    gate.require(
        DEFAULT_DRAFT_PATH.is_file(),
        "STRUCTURE",
        f"missing default draft {safe_relative(DEFAULT_DRAFT_PATH)}",
    )
    for directory in (FEATURES_DIR, RUNS_DIR):
        gate.require(directory.is_dir(), "STRUCTURE", f"missing directory {safe_relative(directory)}")

    if not all(path.exists() for path in EXPECTED_REUSABLE_FILES):
        return

    allowed_root = {"README.md", "validate_sync.py", "batch_feature_updates", "runs"}
    found_root = {path.name for path in SYNC_DIR.iterdir()}
    if found_root != allowed_root:
        gate.error(
            "STRUCTURE",
            f"sync root should contain only {sorted(allowed_root)}; found {sorted(found_root)}",
        )

    expected_feature_entries = {TEMPLATE_PATH.name, DEFAULT_DRAFT_PATH.name}
    found_feature_entries = {path.name for path in FEATURES_DIR.iterdir()}
    if found_feature_entries != expected_feature_entries:
        gate.error(
            "STRUCTURE",
            f"batch_feature_updates must contain exactly {sorted(expected_feature_entries)}; "
            f"found {sorted(found_feature_entries)}",
        )

    for path in SYNC_DIR.rglob("*"):
        if path.is_symlink():
            gate.error("STRUCTURE", f"symlinks are not allowed in process records: {path}")

    run_root_files = {path.name for path in RUNS_DIR.iterdir() if path.is_file()}
    if run_root_files != {RUN_LOG_TEMPLATE_PATH.name}:
        gate.error(
            "STRUCTURE",
            f"runs root should contain only {RUN_LOG_TEMPLATE_PATH.name} as a file; "
            f"found {sorted(run_root_files)}",
        )
    for run_dir in sorted(path for path in RUNS_DIR.iterdir() if path.is_dir()):
        validate_run_folder_shape(run_dir, gate)
        if (run_dir / "PLAN.md").is_file() and (run_dir / "PLAN.sha256").is_file():
            validate_run_hash(run_dir, gate)

    readme = read_text(README_PATH, gate, "README")
    preserved_ids = preserved_ids_from_readme(readme or "", gate)

    template = parse_plan(TEMPLATE_PATH, gate)
    if template is not None:
        gate.require(bool(template.requirements), "TEMPLATE", "batch plan template has no requirement row")
        gate.require(bool(template.tests), "TEMPLATE", "batch plan template has no test row")
    if DEFAULT_DRAFT_PATH.is_file():
        draft = parse_plan(DEFAULT_DRAFT_PATH, gate)
        if draft is not None:
            validate_plan_ids(draft, preserved_ids, gate)
    run_log_template = read_text(RUN_LOG_TEMPLATE_PATH, gate, "RUN_LOG_TEMPLATE")
    if run_log_template is not None:
        validate_run_log_template(run_log_template, gate)


# --- PLAN READINESS AND RUN LINEAGE ---
# Checks that the draft is complete and starts from the correct previous completed run.


def checkbox_blank(value: str) -> bool:
    match = CHECKBOX_RE.fullmatch(value)
    return bool(match and match.group("mark") == " ")


def unresolved(value: str) -> bool:
    return not value.strip() or bool(UNRESOLVED_RE.search(value))


def plan_field(plan: Plan, name: str, gate: Gate) -> str:
    value = plan.fields.get(name, "")
    if not value:
        gate.error("PLAN_FIELD", f"{plan.path}: missing or blank {name!r}")
    return value


def completed_run_directories(gate: Gate, exclude_run: Path | None = None) -> list[Path]:
    completed: list[Path] = []
    if not RUNS_DIR.is_dir():
        return completed
    for run_dir in sorted(path for path in RUNS_DIR.iterdir() if path.is_dir()):
        if exclude_run is not None and run_dir.resolve() == exclude_run.resolve():
            continue
        log = read_text(run_dir / "RUN_LOG.md", gate, "RUN_LOG")
        if log is None:
            continue
        if run_log_field(bullet_fields(log), "status").upper() == "COMPLETE":
            completed.append(run_dir.resolve())
    return completed


def validate_previous_complete_run(
    value: str,
    api_target: str,
    gate: Gate,
    current_run: Path | None = None,
) -> None:
    path = Path(value).expanduser()
    if not path.is_absolute():
        path = CLI_ROOT / path
    try:
        resolved = path.resolve(strict=True)
        runs_root = RUNS_DIR.resolve(strict=True)
    except OSError as exc:
        gate.error("PREVIOUS_RUN", f"cannot resolve previous completed run {path}: {exc}")
        return
    if resolved.parent != runs_root:
        gate.error("PREVIOUS_RUN", f"previous completed run must be directly under {RUNS_DIR}")
        return
    log = read_text(resolved / "RUN_LOG.md", gate, "PREVIOUS_RUN")
    fields = bullet_fields(log or "")
    gate.require(
        run_log_field(fields, "status").upper() == "COMPLETE",
        "PREVIOUS_RUN",
        "referenced previous run is not COMPLETE",
    )
    gate.require(
        run_log_field(fields, "api_target").lower() == api_target.lower(),
        "PREVIOUS_RUN",
        "previous API target differs from the referenced COMPLETE run",
    )
    completed = completed_run_directories(gate, exclude_run=current_run)
    if completed:
        latest = max(completed, key=lambda item: item.name)
        gate.require(
            resolved == latest,
            "PREVIOUS_RUN",
            f"incremental draft must reference latest COMPLETE run {safe_relative(latest)}",
        )


def validate_draft_readiness(
    plan: Plan,
    gate: Gate,
    require_approval: bool,
    current_run: Path | None = None,
) -> None:
    for name in (
        "Run ID",
        "Sync mode",
        "Previous completed run",
        "Previous completed API target",
        "Candidate API `origin/main`, full SHA",
        "Approved API target, full SHA",
        "CLI base branch",
        "CLI base, full SHA",
    ):
        plan_field(plan, name, gate)

    mode = plan.fields.get("Sync mode", "").upper()
    previous_run = plan.fields.get("Previous completed run", "")
    previous = plan.fields.get("Previous completed API target", "")
    api_target = plan.fields.get("Approved API target, full SHA", "")
    if mode not in {"INITIAL_FULL_SYNC", "INCREMENTAL"}:
        gate.error("PLAN_FIELD", f"Sync mode must be INITIAL_FULL_SYNC or INCREMENTAL; found {mode!r}")
    elif mode == "INITIAL_FULL_SYNC":
        gate.require(
            previous.upper().startswith("UNKNOWN"),
            "PLAN_FIELD",
            "INITIAL_FULL_SYNC must record the previous API target as UNKNOWN",
        )
        gate.require(
            previous_run.upper().startswith("NONE"),
            "PLAN_FIELD",
            "INITIAL_FULL_SYNC must record the previous completed run as NONE",
        )
        gate.require(
            not completed_run_directories(gate, exclude_run=current_run),
            "PREVIOUS_RUN",
            "INITIAL_FULL_SYNC is invalid after a COMPLETE synchronization run exists",
        )
    else:
        gate.require(
            bool(FULL_SHA_RE.fullmatch(previous)),
            "PLAN_FIELD",
            "INCREMENTAL must record one full previous API target SHA",
        )
        if previous_run and FULL_SHA_RE.fullmatch(previous):
            validate_previous_complete_run(previous_run, previous, gate, current_run=current_run)
    if previous and not (FULL_SHA_RE.fullmatch(previous) or previous.upper().startswith("UNKNOWN")):
        gate.error(
            "PLAN_FIELD",
            "Previous completed API target must be a full SHA or an explicit UNKNOWN value",
        )

    gate.require(bool(plan.managed), "MANAGED_REVIEW", f"{plan.path}: managed-file review is empty")
    managed_scopes = {row[0] for row in plan.managed}
    for scope in sorted(EXPECTED_MANAGED_SCOPES - managed_scopes):
        gate.error("MANAGED_REVIEW", f"managed-file review is missing {scope}")
    for row in plan.managed:
        result = row[1].upper()
        if result not in ALLOWED_MIRROR_RESULTS:
            gate.error("MANAGED_REVIEW", f"{row[0]} has unresolved/invalid result {row[1]!r}")
        if unresolved(row[2]):
            gate.error("MANAGED_REVIEW", f"{row[0]} has incomplete action/evidence")

    validate_approved_paths(plan, gate)

    gate.require(bool(plan.requirements), "REQUIREMENTS", "plan has no requirements")
    for row in plan.requirements:
        if not checkbox_blank(row[0]):
            gate.error("REQUIREMENTS", f"progress checkbox for {row[1]} must stay blank")
        if row[2].upper() not in ALLOWED_DISPOSITIONS:
            gate.error("REQUIREMENTS", f"{row[1]} has invalid disposition {row[2]!r}")
        if unresolved(row[3]) or unresolved(row[4]):
            gate.error("REQUIREMENTS", f"{row[1]} has incomplete behaviour or source evidence")

    gate.require(bool(plan.tests), "TESTS", "plan has no acceptance tests")
    for row in plan.tests:
        if not checkbox_blank(row[0]):
            gate.error("TESTS", f"progress checkbox for {row[1]} must stay blank")
        if unresolved(row[2]) or unresolved(row[3]):
            gate.error("TESTS", f"{row[1]} has incomplete requirement link or assertion")
        if row[4].strip():
            gate.error("TESTS", f"{row[1]} evidence belongs in RUN_LOG.md, not the plan")

    gate.require(bool(plan.output_contract.strip()), "OUTPUT_CONTRACT", "output/resume contract is empty")
    if unresolved(plan.output_contract):
        gate.error("OUTPUT_CONTRACT", "output/resume contract contains an unresolved placeholder")
    if bool(plan.approval) != bool(plan.approval_at):
        gate.error(
            "APPROVAL",
            "approval name and UTC approval time must either both be blank or both be filled",
        )
    if plan.approval and (len(plan.approval) > 200 or any(ord(c) < 32 for c in plan.approval)):
        gate.error("APPROVAL", "approval name is too long or contains a control character")
    if plan.approval_at and not valid_utc_timestamp(plan.approval_at):
        gate.error(
            "APPROVAL",
            "Approved at, UTC must use exact UTC form YYYY-MM-DDTHH:MM:SSZ",
        )
    if require_approval:
        gate.require(
            bool(plan.approval) and not unresolved(plan.approval),
            "APPROVAL",
            "start-run requires a human name after 'Approved for execution by:'",
        )
        gate.require(
            bool(plan.approval_at) and not unresolved(plan.approval_at),
            "APPROVAL",
            "start-run requires a UTC timestamp after 'Approved at, UTC:'",
        )


# === 3. REPOSITORY PINS AND RUN-RECORD SUPPORT ===
# Shared by validate-draft, start-run, check-run, and finish-run.

# --- GIT REPOSITORY AND COMMIT-PIN CHECKS ---
# Confirms repository identities, trusted main branches, and exact commit references.


def git_process(repo: Path, args: Sequence[str]) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(
        ["git", "-C", str(repo), *args],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=False,
        timeout=30,
    )


def git_bytes(repo: Path, args: Sequence[str], gate: Gate, code: str) -> bytes | None:
    try:
        result = git_process(repo, args)
    except (OSError, subprocess.SubprocessError) as exc:
        gate.error(code, f"git {' '.join(args)} failed: {exc}")
        return None
    if result.returncode:
        error = result.stderr.decode("utf-8", errors="replace").strip()
        gate.error(code, f"git {' '.join(args)} failed: {error}")
        return None
    return result.stdout


def git_text(repo: Path, args: Sequence[str], gate: Gate, code: str) -> str | None:
    output = git_bytes(repo, args, gate, code)
    return output.decode("utf-8", errors="replace").strip() if output is not None else None


def canonical_repo(path: Path, expected_remote: str, gate: Gate, label: str) -> tuple[Path, str] | None:
    root_text = git_text(path, ["rev-parse", "--show-toplevel"], gate, f"{label}_REPO")
    if root_text is None:
        return None
    root = Path(root_text).resolve()
    if root != path.resolve():
        gate.error(f"{label}_REPO", f"use repository root {root}, not {path}")
    remote = git_text(root, ["remote", "get-url", "origin"], gate, f"{label}_REMOTE")
    if remote is not None:
        normalized = normalize_remote(remote)
        gate.require(
            normalized == expected_remote,
            f"{label}_REMOTE",
            f"origin must be {expected_remote}; found {remote!r}",
        )
    main = git_text(
        root,
        ["rev-parse", "--verify", "refs/remotes/origin/main^{commit}"],
        gate,
        f"{label}_MAIN",
    )
    if main is None or not FULL_SHA_RE.fullmatch(main):
        if main is not None:
            gate.error(f"{label}_MAIN", f"origin/main did not resolve to a full SHA: {main!r}")
        return None
    return root, main.lower()


def normalize_remote(value: str) -> str:
    value = value.strip().replace("\\", "/").lower()
    if value.startswith("git@") and ":" in value:
        host, path = value[4:].split(":", 1)
        value = f"{host}/{path}"
    else:
        value = re.sub(r"^(?:https?|ssh|git)://", "", value)
        value = re.sub(r"^[^/@]+@", "", value)
    value = value.rstrip("/")
    if value.endswith(".git"):
        value = value[:-4]
    return value


def object_is_commit(repo: Path, sha: str) -> bool:
    try:
        result = git_process(repo, ["cat-file", "-e", f"{sha}^{{commit}}"])
    except (OSError, subprocess.SubprocessError):
        return False
    return result.returncode == 0


def commit_is_ancestor(repo: Path, ancestor: str, descendant: str) -> bool:
    try:
        result = git_process(repo, ["merge-base", "--is-ancestor", ancestor, descendant])
    except (OSError, subprocess.SubprocessError):
        return False
    return result.returncode == 0


def local_branch_commit(repo: Path, branch: str, gate: Gate) -> str | None:
    """Resolve one explicit local branch without accepting arbitrary revision syntax."""

    if not branch:
        gate.error("CLI_BRANCH", "CLI base branch must not be blank")
        return None
    try:
        checked = git_process(repo, ["check-ref-format", "--branch", branch])
    except (OSError, subprocess.SubprocessError) as exc:
        gate.error("CLI_BRANCH", f"could not validate CLI base branch {branch!r}: {exc}")
        return None
    if checked.returncode:
        gate.error("CLI_BRANCH", f"invalid CLI base branch name: {branch!r}")
        return None
    commit = git_text(
        repo,
        ["rev-parse", "--verify", f"refs/heads/{branch}^{{commit}}"],
        gate,
        "CLI_BRANCH",
    )
    if commit is None:
        return None
    if not FULL_SHA_RE.fullmatch(commit):
        gate.error("CLI_BRANCH", f"CLI base branch did not resolve to a full SHA: {commit!r}")
        return None
    return commit.lower()


def validate_pins(
    plan: Plan,
    api_repo_arg: str,
    gate: Gate,
    *,
    require_current_main: bool,
) -> RepoPins | None:
    api_path = Path(api_repo_arg).expanduser().resolve()
    api_info = canonical_repo(api_path, EXPECTED_API_REMOTE, gate, "API")
    cli_info = canonical_repo(CLI_ROOT, EXPECTED_CLI_REMOTE, gate, "CLI")
    if api_info is None or cli_info is None:
        return None
    api_repo, api_main = api_info
    cli_branch = plan.fields.get("CLI base branch", "")
    cli_branch_head = local_branch_commit(CLI_ROOT, cli_branch, gate)

    api_target = plan.fields.get("Approved API target, full SHA", "").lower()
    cli_base = plan.fields.get("CLI base, full SHA", "").lower()
    candidate = plan.fields.get("Candidate API `origin/main`, full SHA", "").lower()
    for label, value in (("approved API target", api_target), ("CLI base", cli_base)):
        if not FULL_SHA_RE.fullmatch(value):
            gate.error("PIN", f"{label} must be one full 40-character SHA; found {value!r}")
    if candidate and not FULL_SHA_RE.fullmatch(candidate):
        gate.error("PIN", f"candidate API origin/main must be one full SHA; found {candidate!r}")
    if not FULL_SHA_RE.fullmatch(api_target) or not FULL_SHA_RE.fullmatch(cli_base):
        return None

    gate.require(object_is_commit(api_repo, api_target), "PIN", "API target is not a local API commit")
    gate.require(object_is_commit(CLI_ROOT, cli_base), "PIN", "CLI base is not a local CLI commit")
    mode = plan.fields.get("Sync mode", "").upper()
    previous = plan.fields.get("Previous completed API target", "").lower()
    if mode == "INCREMENTAL" and FULL_SHA_RE.fullmatch(previous):
        gate.require(
            object_is_commit(api_repo, previous),
            "PIN",
            "previous API target is not a local API commit",
        )
        try:
            ancestry = git_process(api_repo, ["merge-base", "--is-ancestor", previous, api_target])
        except (OSError, subprocess.SubprocessError) as exc:
            gate.error("PIN", f"could not verify API ancestry: {exc}")
        else:
            gate.require(
                ancestry.returncode == 0,
                "PIN",
                "previous API target is not an ancestor of the approved API target",
            )
    if require_current_main:
        gate.require(api_target == api_main, "PIN", "API target does not equal fetched API origin/main")
        if cli_branch_head is not None:
            gate.require(
                cli_base == cli_branch_head,
                "PIN",
                f"CLI base does not equal local branch {cli_branch!r}",
            )
        if candidate:
            gate.require(candidate == api_main, "PIN", "candidate API SHA does not equal fetched origin/main")
    elif candidate:
        gate.require(candidate == api_target, "PIN", "candidate and approved API target differ")
    return RepoPins(api_repo, api_main, cli_branch, api_target, cli_base)


# --- RUN CREATION AND RECORD MANAGEMENT ---
# Turns an approved draft into a started run and checks its plan, log, and status history.


def resolve_draft(gate: Gate) -> Path | None:
    path = DEFAULT_DRAFT_PATH
    try:
        resolved = path.resolve(strict=True)
    except OSError as exc:
        gate.error("DRAFT", f"cannot resolve draft {path}: {exc}")
        return None
    if resolved != DEFAULT_DRAFT_PATH.resolve():
        gate.error(
            "DRAFT",
            f"default draft must be {DEFAULT_DRAFT_PATH}",
        )
        return None
    return resolved


def safe_run_id(value: str, gate: Gate) -> str | None:
    value = value.strip().lower()
    if not re.fullmatch(r"[a-z0-9](?:[a-z0-9._-]{0,62}[a-z0-9])?", value):
        gate.error(
            "RUN_ID",
            "run ID must be 1-64 lowercase letters, numbers, dots, underscores, or hyphens, "
            "and start/end with a letter or number",
        )
        return None
    if value in {".", "..", "con", "prn", "aux", "nul"}:
        gate.error("RUN_ID", f"unsafe run ID {value!r}")
        return None
    return value


def replace_log_field(text: str, name: str, value: str, gate: Gate) -> str:
    pattern = re.compile(rf"^- {re.escape(name)}:[ \t]*.*$", re.MULTILINE)
    matches = list(pattern.finditer(text))
    if len(matches) != 1:
        gate.error(
            "RUN_LOG_TEMPLATE",
            f"template must contain exactly one '- {name}:' field; found {len(matches)}",
        )
        return text
    return pattern.sub(f"- {name}: `{value}`", text, count=1)


def run_log_field(fields: dict[str, str], key: str) -> str:
    """Read one canonical run-log field by its internal concept name."""

    for name in RUN_LOG_FIELD_NAMES[key]:
        if name in fields:
            return fields[name]
    return ""


def replace_run_log_field(text: str, key: str, value: str, gate: Gate) -> str:
    present = [
        name
        for name in RUN_LOG_FIELD_NAMES[key]
        if re.search(rf"^- {re.escape(name)}:[ \t]*.*$", text, re.MULTILINE)
    ]
    if len(present) != 1:
        gate.error(
            "RUN_LOG_TEMPLATE",
            f"template must contain exactly one field for {key!r}; found {present}",
        )
        return text
    return replace_log_field(text, present[0], value, gate)


def active_run_directories(gate: Gate) -> list[Path]:
    active: list[Path] = []
    if not RUNS_DIR.is_dir():
        return active
    for run_dir in sorted(path for path in RUNS_DIR.iterdir() if path.is_dir()):
        log = read_text(run_dir / "RUN_LOG.md", gate, "RUN_LOG")
        if log is None:
            continue
        if run_log_field(bullet_fields(log), "status").upper() in ACTIVE_RUN_STATUSES:
            active.append(run_dir)
    return active


def acquire_start_lock(gate: Gate) -> Path | None:
    lock_path = RUNS_DIR / ".start-run.lock"
    try:
        descriptor = os.open(lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(f"pid={os.getpid()} started={datetime.now(timezone.utc).isoformat()}\n")
    except FileExistsError:
        gate.error(
            "START_RUN",
            f"another start-run is in progress, or a stale lock needs review: {lock_path}",
        )
        return None
    except OSError as exc:
        gate.error("START_RUN", f"could not acquire start-run lock: {exc}")
        return None
    return lock_path


def release_start_lock(lock_path: Path, gate: Gate) -> None:
    try:
        lock_path.unlink()
    except OSError as exc:
        gate.error("START_RUN", f"could not remove start-run lock {lock_path}: {exc}")


def markdown_cell(value: str) -> str:
    return value.replace("|", "\\|").replace("\r", " ").replace("\n", " ")


def replace_placeholder_row(
    text: str,
    heading: str,
    placeholder: str,
    replacement_rows: Sequence[str],
    gate: Gate,
) -> str:
    heading_match = re.search(rf"^{re.escape(heading)}\s*$", text, re.MULTILINE)
    if heading_match is None:
        gate.error("RUN_LOG_TEMPLATE", f"template is missing {heading!r}")
        return text
    body_start = heading_match.end()
    next_heading = re.search(r"^##\s+", text[body_start:], re.MULTILINE)
    body_end = body_start + next_heading.start() if next_heading else len(text)
    body = text[body_start:body_end]
    if body.count(placeholder) != 1:
        gate.error(
            "RUN_LOG_TEMPLATE",
            f"{heading} must contain exactly one placeholder row {placeholder!r}",
        )
        return text
    updated = body.replace(placeholder, "\n".join(replacement_rows))
    return text[:body_start] + updated + text[body_end:]


def populate_evidence_rows(log: str, plan: Plan, gate: Gate) -> str:
    readme = read_text(README_PATH, gate, "README") or ""
    preserved_ids = preserved_ids_from_readme(readme, gate)
    approved_exceptions = {row[1] for row in plan.exceptions if row[1] != "NONE"}
    managed_rows = [
        f"| {markdown_cell(row[0])} | {markdown_cell(row[1])} | `NOT RUN` |  |" for row in plan.managed
    ]
    requirement_rows = [f"| `{row[1]}` | `NOT RUN` |  |  |" for row in plan.requirements]
    test_rows = [f"| `{row[1]}` | {markdown_cell(row[2])} | `NOT RUN` |  |" for row in plan.tests]
    preserved_rows = [
        f"| `{identifier}` | `NOT RUN` |  |" for identifier in sorted(preserved_ids - approved_exceptions)
    ]
    log = replace_placeholder_row(
        log,
        "## Managed-file results",
        "|  |  | `NOT RUN` |  |",
        managed_rows,
        gate,
    )
    log = replace_placeholder_row(
        log,
        "## Requirement evidence",
        "|  | `NOT RUN` |  |  |",
        requirement_rows,
        gate,
    )
    log = replace_placeholder_row(
        log,
        "## Acceptance-test evidence",
        "|  |  | `NOT RUN` |  |",
        test_rows,
        gate,
    )
    log = replace_placeholder_row(
        log,
        "## Preserved CLI behaviour",
        "|  | `NOT RUN` |  |",
        preserved_rows,
        gate,
    )
    return log


def validate_run_log_template(template: str, gate: Gate) -> None:
    """Check every fixed field and placeholder needed to generate one run log."""

    for name in (
        "Run ID",
        "Run folder",
        "Plan path",
        "Plan SHA-256 file",
        "Started, UTC",
    ):
        matches = re.findall(rf"^- {re.escape(name)}:[ \t]*.*$", template, re.MULTILINE)
        if len(matches) != 1:
            gate.error(
                "RUN_LOG_TEMPLATE",
                f"template must contain exactly one '- {name}:' field; found {len(matches)}",
            )
    for key, names in RUN_LOG_FIELD_NAMES.items():
        present = [
            name for name in names if re.search(rf"^- {re.escape(name)}:[ \t]*.*$", template, re.MULTILINE)
        ]
        if len(present) != 1:
            gate.error(
                "RUN_LOG_TEMPLATE",
                f"template must contain exactly one field for {key!r}; found {present}",
            )
    for heading, placeholder in (
        ("## Managed-file results", "|  |  | `NOT RUN` |  |"),
        ("## Requirement evidence", "|  | `NOT RUN` |  |  |"),
        ("## Acceptance-test evidence", "|  |  | `NOT RUN` |  |"),
        ("## Preserved CLI behaviour", "|  | `NOT RUN` |  |"),
    ):
        replace_placeholder_row(template, heading, placeholder, [placeholder], gate)

    start_history = "|  | `NOT STARTED` | `IMPLEMENTING` | Approved plan locked and real work started. |"
    if template.count(start_history) != 1:
        gate.error("RUN_LOG_TEMPLATE", "template must contain one initial status-history row")
    first_attempt = "| `1` |  |  | `IN PROGRESS` |  |"
    if template.count(first_attempt) != 1:
        gate.error("RUN_LOG_TEMPLATE", "template must contain one initial attempt row")

    command_section = section_text(template, "## Command and decision log")
    command_names = []
    for line in command_section.splitlines():
        row = split_table_row(line)
        if len(row) == 5 and not is_separator_row(row) and row[0].lower() != "utc timestamp":
            command_names.append(row[2])
    for name in REQUIRED_COMMAND_PHASES:
        if command_names.count(name) != 1:
            gate.error(
                "RUN_LOG_TEMPLATE",
                f"template must contain one command row for {name!r}",
            )


def create_run(plan: Plan, run_id: str, gate: Gate) -> Path | None:
    template = read_text(RUN_LOG_TEMPLATE_PATH, gate, "RUN_LOG_TEMPLATE")
    if template is None:
        return None
    validate_run_log_template(template, gate)
    if gate.errors:
        return None
    digest = hashlib.sha256(plan.raw).hexdigest()
    timestamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H-%M-%S.%fZ")
    final_dir = RUNS_DIR / f"{timestamp}_{run_id}"
    relative_plan = safe_relative(final_dir / "PLAN.md")
    started = datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
    values = {
        "Run ID": run_id,
        "Run folder": safe_relative(final_dir),
        "Plan path": relative_plan,
        "Plan SHA-256 file": safe_relative(final_dir / "PLAN.sha256"),
        "Started, UTC": started,
    }
    log = template
    for name, value in values.items():
        if re.search(rf"^- {re.escape(name)}:[ \t]*.*$", log, re.MULTILINE):
            log = replace_log_field(log, name, value, gate)
        else:
            gate.error("RUN_LOG_TEMPLATE", f"template is missing required field {name!r}")
    for key, value in (
        ("plan_hash", digest),
        ("api_target", plan.fields["Approved API target, full SHA"]),
        ("cli_branch", plan.fields["CLI base branch"]),
        ("cli_base", plan.fields["CLI base, full SHA"]),
        ("status", "IMPLEMENTING"),
    ):
        log = replace_run_log_field(log, key, value, gate)
    log = populate_evidence_rows(log, plan, gate)
    start_history = "|  | `NOT STARTED` | `IMPLEMENTING` | Approved plan locked and real work started. |"
    if log.count(start_history) != 1:
        gate.error("RUN_LOG_TEMPLATE", "template must contain one initial status-history row")
    else:
        log = log.replace(
            start_history,
            f"| {started} | `NOT STARTED` | `IMPLEMENTING` | Approved plan locked and real work started. |",
        )
    first_attempt = "| `1` |  |  | `IN PROGRESS` |  |"
    if log.count(first_attempt) != 1:
        gate.error("RUN_LOG_TEMPLATE", "template must contain one initial attempt row")
    else:
        log = log.replace(
            first_attempt,
            f"| `1` | {started} |  | `IN PROGRESS` | Real work started. |",
        )
    if gate.errors:
        return None

    temp_dir = RUNS_DIR / f".creating-{uuid.uuid4().hex}"
    try:
        temp_dir.mkdir(exist_ok=False)
        (temp_dir / "PLAN.md").write_bytes(plan.raw)
        (temp_dir / "PLAN.sha256").write_text(f"{digest}  PLAN.md\n", encoding="utf-8", newline="\n")
        (temp_dir / "RUN_LOG.md").write_text(log, encoding="utf-8", newline="\n")
        if final_dir.exists():
            raise FileExistsError(f"run folder already exists: {final_dir}")
        temp_dir.replace(final_dir)
    except OSError as exc:
        gate.error("START_RUN", f"could not create run atomically: {exc}")
        shutil.rmtree(temp_dir, ignore_errors=True)
        return None
    return final_dir


def resolve_run_dir(value: str, gate: Gate) -> Path | None:
    path = Path(value).expanduser()
    if not path.is_absolute():
        path = CLI_ROOT / path
    try:
        resolved = path.resolve(strict=True)
        runs = RUNS_DIR.resolve(strict=True)
    except OSError as exc:
        gate.error("RUN_FOLDER", f"cannot resolve run folder {path}: {exc}")
        return None
    if resolved.parent != runs:
        gate.error("RUN_FOLDER", f"run folder must be a direct child of {RUNS_DIR}")
        return None
    return resolved


def validate_run_records(run_dir: Path, gate: Gate) -> tuple[Plan | None, dict[str, str], str | None]:
    validate_run_folder_shape(run_dir, gate)
    digest = validate_run_hash(run_dir, gate)
    plan = parse_plan(run_dir / "PLAN.md", gate)
    log_text = read_text(run_dir / "RUN_LOG.md", gate, "RUN_LOG")
    fields = bullet_fields(log_text or "")
    for name in ("Run ID", "Plan path", "Started, UTC"):
        if not fields.get(name):
            gate.error("RUN_LOG", f"RUN_LOG.md is missing {name!r}")
    for key in ("plan_hash", "api_target", "cli_base", "status"):
        if not run_log_field(fields, key):
            gate.error("RUN_LOG", f"RUN_LOG.md is missing field for {key!r}")
    status = run_log_field(fields, "status").upper()
    if status and status not in ALLOWED_RUN_STATUSES:
        gate.error("RUN_LOG", f"invalid run status {status!r}")
    if log_text is not None:
        validate_status_history(log_text, status, gate)
    if digest is not None:
        gate.require(
            run_log_field(fields, "plan_hash").lower() == digest,
            "RUN_LOG",
            "run log plan hash differs from PLAN.sha256",
        )
    expected_plan_path = safe_relative(run_dir / "PLAN.md")
    gate.require(
        fields.get("Plan path") == expected_plan_path,
        "RUN_LOG",
        f"Plan path must be {expected_plan_path}",
    )
    if fields.get("Run folder"):
        gate.require(
            fields["Run folder"] == safe_relative(run_dir),
            "RUN_LOG",
            f"Run folder must be {safe_relative(run_dir)}",
        )
    if fields.get("Plan SHA-256 file"):
        gate.require(
            fields["Plan SHA-256 file"] == safe_relative(run_dir / "PLAN.sha256"),
            "RUN_LOG",
            f"Plan SHA-256 file must be {safe_relative(run_dir / 'PLAN.sha256')}",
        )
    if plan is not None:
        gate.require(bool(plan.approval), "APPROVAL", "locked plan has no execution approval")
        gate.require(
            run_log_field(fields, "api_target").lower()
            == plan.fields.get("Approved API target, full SHA", "").lower(),
            "RUN_LOG",
            "run log API target differs from locked plan",
        )
        gate.require(
            run_log_field(fields, "cli_branch") == plan.fields.get("CLI base branch", ""),
            "RUN_LOG",
            "run log CLI base branch differs from locked plan",
        )
        gate.require(
            run_log_field(fields, "cli_base").lower() == plan.fields.get("CLI base, full SHA", "").lower(),
            "RUN_LOG",
            "run log CLI base differs from locked plan",
        )
    return plan, fields, log_text


def validate_status_history(log_text: str, current_status: str, gate: Gate) -> None:
    allowed_transitions = {
        ("NOT STARTED", "IMPLEMENTING"),
        ("IMPLEMENTING", "VERIFYING"),
        ("IMPLEMENTING", "STOPPED"),
        ("IMPLEMENTING", "SUPERSEDED"),
        ("VERIFYING", "STOPPED"),
        ("VERIFYING", "SUPERSEDED"),
        ("VERIFYING", "COMPLETE"),
        ("STOPPED", "IMPLEMENTING"),
        ("STOPPED", "VERIFYING"),
        ("STOPPED", "SUPERSEDED"),
    }
    rows: list[tuple[str, ...]] = []
    for line in section_text(log_text, "## Status history").splitlines():
        row = tuple(split_table_row(line))
        if row and not is_separator_row(row) and row[0].lower() != "utc timestamp":
            rows.append(row)
    if not rows:
        gate.error("RUN_STATUS", "RUN_LOG.md has no status-history rows")
        return
    if len(rows[0]) == 4 and rows[0][1:3] != ("NOT STARTED", "IMPLEMENTING"):
        gate.error(
            "RUN_STATUS",
            "status history must begin with 'NOT STARTED' -> 'IMPLEMENTING'",
        )
    previous_to = ""
    previous_timestamp: datetime | None = None
    for index, row in enumerate(rows):
        if len(row) != 4:
            gate.error("RUN_STATUS", f"malformed status-history row: {row!r}")
            continue
        timestamp, before, after, reason = row
        if not valid_utc_timestamp(timestamp):
            gate.error("RUN_STATUS", f"invalid status-history timestamp {timestamp!r}")
        else:
            parsed_timestamp = datetime.strptime(timestamp, "%Y-%m-%dT%H:%M:%SZ")
            if previous_timestamp is not None and parsed_timestamp < previous_timestamp:
                gate.error("RUN_STATUS", "status-history timestamps are out of order")
            previous_timestamp = parsed_timestamp
        if (before, after) not in allowed_transitions:
            gate.error("RUN_STATUS", f"invalid status transition {before!r} -> {after!r}")
        if index and before != previous_to:
            gate.error(
                "RUN_STATUS",
                f"status history is discontinuous: expected {previous_to!r}, found {before!r}",
            )
        if unresolved(reason):
            gate.error("RUN_STATUS", "status transition has no reason or approval")
        previous_to = after
    if previous_to:
        gate.require(
            previous_to == current_status,
            "RUN_STATUS",
            f"top-level status {current_status!r} differs from history {previous_to!r}",
        )


# === 4. START-RUN, CHECK-RUN, AND FINISH-RUN SAFETY ===
# Checks the checkout, changed files, upstream mirrors, and recorded evidence.

# --- CHANGE-SCOPE AND ARTIFACT SAFETY CHECKS ---
# Rejects unapproved paths, unsafe files, generated output, secrets, and oversized files.


def changed_paths(base: str, gate: Gate) -> set[str]:
    output = git_bytes(CLI_ROOT, ["diff", "--name-only", "-z", base, "--"], gate, "GIT_DIFF")
    staged = git_bytes(
        CLI_ROOT,
        ["diff", "--cached", "--name-only", "-z", base, "--"],
        gate,
        "GIT_INDEX",
    )
    untracked = git_bytes(CLI_ROOT, ["ls-files", "--others", "--exclude-standard", "-z"], gate, "GIT_STATUS")
    paths: set[str] = set()
    for data in (output, staged, untracked):
        if data is None:
            continue
        paths.update(
            item.decode("utf-8", errors="surrogateescape").replace("\\", "/")
            for item in data.split(b"\0")
            if item
        )
    unmerged = git_bytes(CLI_ROOT, ["diff", "--name-only", "--diff-filter=U", "-z"], gate, "GIT_STATUS")
    if unmerged:
        names = [item.decode("utf-8", errors="replace") for item in unmerged.split(b"\0") if item]
        gate.error("GIT_STATUS", f"unmerged paths exist: {', '.join(names)}")
    return paths


def is_draft_record_path(path: str) -> bool:
    return path == safe_relative(DEFAULT_DRAFT_PATH)


def is_selected_run_record_path(path: str, run_dir: Path) -> bool:
    return path in {safe_relative(run_dir / filename) for filename in RUN_RECORD_FILES}


def implementation_path_is_within_ceiling(path: str) -> bool:
    return path in IMPLEMENTATION_ALLOWED_FILES or any(
        path.startswith(prefix) for prefix in IMPLEMENTATION_ALLOWED_PREFIXES
    )


def approved_path_matches(path: str, rule: str) -> bool:
    return path.startswith(rule) if rule.endswith("/") else path == rule


def validate_approved_paths(plan: Plan, gate: Gate) -> None:
    gate.require(
        bool(plan.approved_paths),
        "APPROVED_PATHS",
        f"{plan.path}: approved implementation paths table is empty",
    )
    normalized: list[str] = []
    casefolded: dict[str, str] = {}
    for row in plan.approved_paths:
        rule, basis = row
        prefix = rule.endswith("/")
        body = rule[:-1] if prefix else rule
        parts = body.split("/")
        valid = bool(body) and all(parts) and all(part not in {".", ".."} for part in parts)
        valid = valid and not (
            rule.startswith("/")
            or "\\" in rule
            or ":" in rule
            or any(character in rule for character in "*?[]")
            or any(ord(character) < 32 for character in rule)
        )
        if not valid:
            gate.error(
                "APPROVED_PATHS",
                f"{plan.path}: unsafe approved path or prefix {rule!r}",
            )
            continue
        within_ceiling = (
            any(rule.startswith(allowed) for allowed in IMPLEMENTATION_ALLOWED_PREFIXES)
            if prefix
            else implementation_path_is_within_ceiling(rule)
        )
        gate.require(
            within_ceiling,
            "APPROVED_PATHS",
            f"{plan.path}: approved path exceeds the fixed safety ceiling: {rule}",
        )
        if unresolved(basis):
            gate.error("APPROVED_PATHS", f"{rule} has no approval basis")
        folded = rule.casefold()
        if folded in casefolded:
            gate.error(
                "APPROVED_PATHS",
                f"duplicate or case-colliding approved paths: {casefolded[folded]!r} and {rule!r}",
            )
        else:
            casefolded[folded] = rule
            normalized.append(rule)

    for index, left in enumerate(normalized):
        for right in normalized[index + 1 :]:
            if approved_path_matches(right.rstrip("/"), left) or approved_path_matches(
                left.rstrip("/"), right
            ):
                gate.error(
                    "APPROVED_PATHS",
                    f"overlapping approved paths are ambiguous: {left!r} and {right!r}",
                )


def validate_changed_scope(paths: set[str], plan: Plan, run_dir: Path, gate: Gate) -> None:
    approved = tuple(row[0] for row in plan.approved_paths)
    for path in sorted(paths):
        if is_draft_record_path(path) or is_selected_run_record_path(path, run_dir):
            continue
        if not implementation_path_is_within_ceiling(path):
            gate.error("CHANGE_SCOPE", f"change is outside the fixed safety ceiling: {path}")
        elif not any(approved_path_matches(path, rule) for rule in approved):
            gate.error("CHANGE_SCOPE", f"change is not approved by locked PLAN.md: {path}")


def validate_process_at_base(base: str, gate: Gate) -> None:
    for path in sorted(EXPECTED_REUSABLE_FILES):
        relative = safe_relative(path)
        expected = git_bytes(
            CLI_ROOT,
            ["show", f"{base}:{relative}"],
            gate,
            "PROCESS_BASE",
        )
        if expected is None:
            continue
        try:
            actual = path.read_bytes()
        except OSError as exc:
            gate.error("PROCESS_BASE", f"cannot read reusable process file {relative}: {exc}")
            continue
        if actual != expected:
            gate.error(
                "PROCESS_BASE",
                f"reusable process file differs from pinned CLI base: {relative}",
            )


def validate_start_checkout(pins: RepoPins, gate: Gate) -> None:
    head = git_text(CLI_ROOT, ["rev-parse", "HEAD"], gate, "CLI_HEAD")
    branch = git_text(CLI_ROOT, ["symbolic-ref", "--short", "HEAD"], gate, "CLI_BRANCH")
    if branch is not None:
        gate.require(
            branch == pins.cli_branch,
            "CLI_BRANCH",
            f"start-run requires checked-out CLI branch {pins.cli_branch!r}",
        )
    if head is not None:
        gate.require(
            head.lower() == pins.cli_base,
            "CLI_HEAD",
            "start-run requires CLI HEAD to equal the pinned CLI branch base",
        )
    validate_process_at_base(pins.cli_base, gate)
    paths = changed_paths(pins.cli_base, gate)
    for path in sorted(paths):
        if not is_draft_record_path(path):
            gate.error(
                "START_STATUS",
                f"start-run permits only changes to {safe_relative(DEFAULT_DRAFT_PATH)}; found {path}",
            )
    validate_artifacts(paths, gate)
    validate_ignored_risks(gate)


def validate_progress_checkout(pins: RepoPins, gate: Gate) -> str | None:
    head = git_text(CLI_ROOT, ["rev-parse", "HEAD"], gate, "CLI_HEAD")
    branch = git_text(CLI_ROOT, ["symbolic-ref", "--short", "HEAD"], gate, "CLI_BRANCH")
    if branch is not None:
        gate.require(
            branch == pins.cli_branch,
            "CLI_BRANCH",
            f"current CLI branch must remain {pins.cli_branch!r}",
        )
    if head is None:
        return None
    gate.require(
        commit_is_ancestor(CLI_ROOT, pins.cli_base, head),
        "CLI_HEAD",
        "current CLI HEAD does not descend from the locked CLI base",
    )
    return head.lower()


def validate_finish_checkout(pins: RepoPins, fields: dict[str, str], run_dir: Path, gate: Gate) -> None:
    head = validate_progress_checkout(pins, gate)
    implementation_commit = run_log_field(fields, "implementation_commit").lower()
    if head is not None and FULL_SHA_RE.fullmatch(implementation_commit):
        gate.require(
            implementation_commit == head,
            "IMPLEMENTATION_COMMIT",
            "recorded CLI implementation commit must equal current HEAD",
        )
        gate.require(
            commit_is_ancestor(CLI_ROOT, pins.cli_base, implementation_commit),
            "IMPLEMENTATION_COMMIT",
            "recorded implementation commit does not descend from the locked CLI base",
        )
    working_paths = changed_paths(head or "HEAD", gate)
    for path in sorted(working_paths):
        if not (is_draft_record_path(path) or is_selected_run_record_path(path, run_dir)):
            gate.error(
                "FINAL_STATUS",
                f"non-process implementation change is not committed at finish: {path}",
            )
    validate_artifacts(working_paths, gate)


def inspect_content(path: str, label: str, content: bytes, gate: Gate) -> None:
    pure = PurePosixPath(path)
    lower_parts = {part.lower() for part in pure.parts}
    lower_name = pure.name.lower()
    unsafe_env = lower_name == ".env" or (
        lower_name.startswith(".env.") and lower_name not in SAFE_ENV_EXAMPLES
    )
    secretish_name = bool(
        re.search(r"(?:^|[._-])(?:credential|credentials|secret|secrets)(?:[._-]|$)", lower_name)
    )
    if pure.suffix.lower() in UNSAFE_SUFFIXES:
        gate.error("UNSAFE_FILE", f"{label}: unsafe file type {path}")
    if lower_parts & UNSAFE_PARTS or lower_name in UNSAFE_NAMES or unsafe_env or secretish_name:
        gate.error("UNSAFE_FILE", f"{label}: generated/sensitive path {path}")
    if len(content) > MAX_CHANGED_FILE_SIZE:
        gate.error("UNSAFE_FILE", f"{label}: {path} is larger than {MAX_CHANGED_FILE_SIZE} bytes")
    if b"\0" in content:
        gate.error("UNSAFE_FILE", f"{label}: binary content in {path}")
    for secret_name, pattern in SECRET_PATTERNS:
        if pattern.search(content):
            gate.error("SECRET", f"{label}: possible {secret_name} in {path}")


def try_git_bytes(repo: Path, args: Sequence[str]) -> bytes | None:
    try:
        result = git_process(repo, args)
    except (OSError, subprocess.SubprocessError):
        return None
    return result.stdout if result.returncode == 0 else None


def validate_artifacts(paths: set[str], gate: Gate) -> None:
    for relative in sorted(paths):
        path = CLI_ROOT / Path(relative)
        if path.is_symlink():
            gate.error("UNSAFE_FILE", f"working tree symlink is not allowed: {relative}")
        elif path.is_file():
            try:
                inspect_content(relative, "working tree", path.read_bytes(), gate)
            except OSError as exc:
                gate.error("UNSAFE_FILE", f"cannot inspect {relative}: {exc}")

        index = try_git_bytes(CLI_ROOT, ["show", f":{relative}"])
        if index is not None:
            inspect_content(relative, "Git index", index, gate)
        stage = try_git_bytes(CLI_ROOT, ["ls-files", "-s", "--", relative])
        if stage:
            modes = {line.split(None, 1)[0] for line in stage.splitlines() if line}
            if any(mode != b"100644" and mode != b"100755" for mode in modes):
                gate.error("UNSAFE_FILE", f"unsupported Git mode for {relative}: {sorted(modes)!r}")


def risky_ignored_filename(name: str) -> bool:
    lower = name.lower()
    return (
        lower == ".env"
        or lower.startswith(".env.")
        or lower in UNSAFE_NAMES
        or Path(lower).suffix in UNSAFE_SUFFIXES
        or bool(
            re.search(
                r"(?:^|[._-])(?:credential|credentials|secret|secrets)(?:[._-]|$)",
                lower,
            )
        )
    )


def focused_risky_candidates(gate: Gate) -> tuple[set[str], set[str]]:
    """Find risky files/directories while pruning normal dependency and cache trees."""

    files: set[str] = set()
    directories: set[str] = set()
    pending = [CLI_ROOT]
    while pending:
        directory = pending.pop()
        try:
            entries = list(os.scandir(directory))
        except OSError as exc:
            gate.error("IGNORED_RISK", f"cannot inspect working directory {directory}: {exc}")
            continue
        for entry in entries:
            lower_name = entry.name.lower()
            path = Path(entry.path)
            try:
                symlink = entry.is_symlink()
                junction = path.is_junction()
                is_directory = entry.is_dir(follow_symlinks=False) or junction
            except OSError as exc:
                gate.error("IGNORED_RISK", f"cannot inspect working path {path}: {exc}")
                continue
            relative = path.relative_to(CLI_ROOT).as_posix()
            if lower_name in ROUTINE_IGNORED_DIRECTORIES and (is_directory or symlink):
                continue
            if lower_name in RISKY_IGNORED_DIRECTORIES and (is_directory or symlink):
                directories.add(relative)
                continue
            if is_directory:
                if not symlink and not junction:
                    pending.append(path)
                continue
            if risky_ignored_filename(entry.name):
                files.add(relative)
    return files, directories


def ignored_paths(paths: set[str], gate: Gate) -> set[str]:
    if not paths:
        return set()
    payload = b"\0".join(path.encode("utf-8", errors="surrogateescape") for path in sorted(paths)) + b"\0"
    try:
        result = subprocess.run(
            ["git", "-C", str(CLI_ROOT), "check-ignore", "-z", "--stdin"],
            input=payload,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=False,
            timeout=30,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        gate.error("IGNORED_RISK", f"git check-ignore failed: {exc}")
        return set()
    if result.returncode not in {0, 1}:
        detail = result.stderr.decode("utf-8", errors="replace").strip()
        gate.error("IGNORED_RISK", f"git check-ignore failed: {detail}")
        return set()
    return {
        item.decode("utf-8", errors="surrogateescape").replace("\\", "/")
        for item in result.stdout.split(b"\0")
        if item
    }


def validate_ignored_risks(gate: Gate) -> None:
    files, directories = focused_risky_candidates(gate)
    ignored = ignored_paths(files | directories, gate)
    for relative in sorted(directories & ignored):
        gate.error("IGNORED_RISK", f"ignored risky directory exists: {relative}")
    for relative in sorted(files & ignored):
        path = CLI_ROOT / Path(relative)
        if path.is_symlink():
            gate.error("IGNORED_RISK", f"ignored risky symlink exists: {relative}")
            continue
        try:
            size = path.stat().st_size
            content = path.read_bytes() if size <= MAX_CHANGED_FILE_SIZE else b""
        except OSError as exc:
            gate.error("IGNORED_RISK", f"cannot inspect ignored risky file {relative}: {exc}")
            continue
        inspect_content(relative, "ignored working tree", content, gate)
        if size > MAX_CHANGED_FILE_SIZE:
            gate.error(
                "UNSAFE_FILE",
                f"ignored working tree: {relative} is larger than {MAX_CHANGED_FILE_SIZE} bytes",
            )


# --- UPSTREAM INVENTORY AND MIRROR VERIFICATION ---
# Compares the pinned API files with the CLI and proves planned mirror actions are correct.


def api_tree(api_repo: Path, sha: str, prefix: str, gate: Gate) -> dict[str, tuple[str, str]]:
    output = git_bytes(
        api_repo,
        ["ls-tree", "-r", "-z", "--full-tree", sha, "--", prefix],
        gate,
        "MIRROR_INVENTORY",
    )
    entries: dict[str, tuple[str, str]] = {}
    if output is None:
        return entries
    for raw in output.split(b"\0"):
        if not raw:
            continue
        metadata, raw_path = raw.split(b"\t", 1)
        mode, kind, object_id = metadata.decode("ascii").split()
        path = raw_path.decode("utf-8", errors="surrogateescape")
        if kind != "blob" or mode not in {"100644", "100755"}:
            gate.error("MIRROR_INVENTORY", f"unsupported API tree entry {mode} {kind} {path}")
            continue
        entries[path] = (mode, object_id)
    return entries


def compare_blob(api_repo: Path, object_id: str, destination: str, gate: Gate) -> None:
    expected = git_bytes(api_repo, ["cat-file", "blob", object_id], gate, "MIRROR_CONTENT")
    target = CLI_ROOT / Path(destination)
    if expected is None:
        return
    try:
        actual = target.read_bytes()
    except OSError as exc:
        gate.error("MIRROR_CONTENT", f"cannot read CLI mirror {destination}: {exc}")
        return
    if actual != expected:
        gate.error("MIRROR_CONTENT", f"CLI mirror differs from pinned API: {destination}")


def tree_entry(repo: Path, sha: str, path: str, gate: Gate, code: str) -> tuple[str, str] | None:
    entries = api_tree(repo, sha, path, gate)
    entry = entries.get(path)
    if len(entries) > 1:
        gate.error(code, f"expected one tree entry for {path}; found {sorted(entries)}")
    return entry


def one_mirror_decision(pins: RepoPins, source: str, destination: str, gate: Gate) -> str:
    upstream = tree_entry(pins.api_repo, pins.api_target, source, gate, "MANAGED_DECISION")
    baseline = tree_entry(CLI_ROOT, pins.cli_base, destination, gate, "MANAGED_DECISION")
    if upstream is None:
        return "DELETE" if baseline is not None else "MATCHES"
    if baseline is None:
        return "ADD"
    return "MATCHES" if upstream == baseline else "REPLACE"


def rubric_decision(pins: RepoPins, gate: Gate) -> tuple[str, tuple[str, ...]]:
    upstream = api_tree(pins.api_repo, pins.api_target, "rubrics", gate)
    baseline = api_tree(CLI_ROOT, pins.cli_base, "rubrics", gate)
    paths = sorted(set(upstream) | set(baseline))
    actions: list[str] = []
    evidence_paths: list[str] = []
    for path in paths:
        if path not in baseline:
            action = "ADD"
        elif path not in upstream:
            action = "DELETE"
        elif upstream[path] != baseline[path]:
            action = "REPLACE"
        else:
            continue
        actions.append(action)
        evidence_paths.append(path)
    if not actions:
        return "MATCHES", ()
    if len(actions) == 1:
        return actions[0], tuple(evidence_paths)
    return "MIXED", tuple(evidence_paths)


def validate_managed_decisions(plan: Plan, pins: RepoPins, gate: Gate) -> None:
    rows = {row[0]: row for row in plan.managed}
    if len(rows) != len(plan.managed):
        gate.error("MANAGED_DECISION", "managed-file review contains duplicate scope rows")

    expected_rubrics, changed_rubrics = rubric_decision(pins, gate)
    rubric_row = rows.get("rubrics/")
    if rubric_row is not None:
        gate.require(
            rubric_row[1].upper() == expected_rubrics,
            "MANAGED_DECISION",
            f"rubrics/ is classified {rubric_row[1]!r}; actual result is {expected_rubrics}",
        )
        for path in changed_rubrics:
            if path not in rubric_row[2]:
                gate.error(
                    "MANAGED_DECISION",
                    f"rubrics/ evidence does not name changed path {path}",
                )
        if expected_rubrics != "MATCHES" and not any(
            approved_path_matches("rubrics/", row[0]) for row in plan.approved_paths
        ):
            gate.error("APPROVED_PATHS", "changed rubric mirror is not an approved path")

    for source, destination in MIRRORED_FILES.items():
        row = rows.get(source)
        if row is None:
            continue
        expected = one_mirror_decision(pins, source, destination, gate)
        gate.require(
            row[1].upper() == expected,
            "MANAGED_DECISION",
            f"{source} is classified {row[1]!r}; actual result is {expected}",
        )
        if expected != "MATCHES" and not any(
            approved_path_matches(destination, approved[0]) for approved in plan.approved_paths
        ):
            gate.error(
                "APPROVED_PATHS",
                f"changed mirror destination is not approved by PLAN.md: {destination}",
            )


def validate_api_core_inventory(pins: RepoPins, gate: Gate) -> None:
    core_inventory = set(api_tree(pins.api_repo, pins.api_target, "src/llm_evaluations", gate))
    for path in sorted(EXPECTED_API_CORE - core_inventory):
        gate.error("MIRROR_INVENTORY", f"pinned API core module is missing: {path}")
    for path in sorted(core_inventory - EXPECTED_API_CORE):
        gate.error("MIRROR_INVENTORY", f"unexpected pinned API core module requires review: {path}")


def validate_exact_mirrors(pins: RepoPins, gate: Gate) -> None:
    validate_api_core_inventory(pins, gate)

    for source, destination in MIRRORED_FILES.items():
        entry = api_tree(pins.api_repo, pins.api_target, source, gate).get(source)
        if entry is None:
            target = CLI_ROOT / Path(destination)
            if target.exists() or target.is_symlink():
                gate.error(
                    "MIRROR_INVENTORY",
                    f"CLI mirror must be deleted because the pinned API lacks {source}: {destination}",
                )
            continue
        compare_blob(pins.api_repo, entry[1], destination, gate)

    upstream = api_tree(pins.api_repo, pins.api_target, "rubrics", gate)
    upstream_rel = {path.removeprefix("rubrics/"): entry for path, entry in upstream.items()}
    local_root = CLI_ROOT / "rubrics"
    local_rel: set[str] = set()
    if local_root.is_dir():
        for path in local_root.rglob("*"):
            if path.is_symlink():
                gate.error("MIRROR_INVENTORY", f"CLI rubric may not be a symlink: {path}")
            elif path.is_file():
                local_rel.add(path.relative_to(local_root).as_posix())
    elif upstream:
        gate.error("MIRROR_INVENTORY", "CLI rubrics directory is missing")
    for relative in sorted(set(upstream_rel) - local_rel):
        gate.error("MIRROR_INVENTORY", f"CLI rubric is missing: rubrics/{relative}")
    for relative in sorted(local_rel - set(upstream_rel)):
        gate.error("MIRROR_INVENTORY", f"CLI has extra rubric: rubrics/{relative}")
    for relative in sorted(set(upstream_rel) & local_rel):
        compare_blob(pins.api_repo, upstream_rel[relative][1], f"rubrics/{relative}", gate)


# --- RUN EVIDENCE AND COMMAND-LOG VALIDATION ---
# Checks that every required command, requirement, test, and preserved behaviour has evidence.


def evidence_rows(log_text: str, gate: Gate) -> dict[str, tuple[str, str]]:
    """Return ID -> (result, evidence) from the three named evidence tables."""

    evidence: dict[str, tuple[str, str]] = {}
    recognized_results = (
        PASS_RESULTS
        | NOT_APPLICABLE_RESULTS
        | {
            "FAIL",
            "FAILED",
            "NOT RUN",
            "IN PROGRESS",
        }
    )
    sections = (
        ("## Requirement evidence", REQUIREMENT_ID_RE, 4, 1, "requirement"),
        ("## Acceptance-test evidence", TEST_ID_RE, 4, 2, "test"),
        ("## Preserved CLI behaviour", PRESERVED_ID_RE, 3, 1, "preserved id"),
    )
    for heading, id_pattern, width, result_index, header_name in sections:
        section = section_text(log_text, heading)
        if not section:
            gate.error("EVIDENCE", f"RUN_LOG.md is missing {heading}")
            continue
        for line in section.splitlines():
            row = split_table_row(line)
            if not row or is_separator_row(row):
                continue
            identifier = row[0]
            if identifier.lower() == header_name or not identifier:
                continue
            if len(row) != width:
                gate.error(
                    "EVIDENCE",
                    f"malformed row in {heading}; expected {width} cells, found {len(row)}: {row!r}",
                )
                continue
            if not id_pattern.fullmatch(identifier):
                gate.error("EVIDENCE", f"invalid ID {identifier!r} in {heading}")
                continue
            if identifier in evidence:
                gate.error("EVIDENCE", f"RUN_LOG.md has duplicate evidence row for {identifier}")
                continue
            result = row[result_index].upper()
            if result not in recognized_results:
                gate.error(
                    "EVIDENCE",
                    f"invalid result {row[result_index]!r} for {identifier} in {heading}",
                )
            detail = " | ".join(row[result_index + 1 :]).strip()
            evidence[identifier] = (result, detail)
    return evidence


def passing_command_result(value: str) -> bool:
    return bool(re.fullmatch(r"PASS \(EXIT 0\)", value.strip(), flags=re.IGNORECASE))


def validate_command_log(log_text: str, status: str, gate: Gate) -> None:
    section = section_text(log_text, "## Command and decision log")
    rows = [
        tuple(cells)
        for line in section.splitlines()
        if (cells := split_table_row(line))
        and not is_separator_row(cells)
        and cells[0].lower() not in {"utc timestamp", "command"}
    ]
    by_phase: dict[str, tuple[str, ...]] = {}
    for row in rows:
        if len(row) != 5:
            gate.error("EVIDENCE", f"malformed command/result row: {row!r}")
            continue
        phase = row[2]
        if phase in by_phase:
            gate.error("EVIDENCE", f"duplicate command/result row for {phase!r}")
            continue
        by_phase[phase] = row
    for phase in REQUIRED_COMMAND_PHASES:
        if phase not in by_phase:
            gate.error("EVIDENCE", f"missing mandatory command/result row {phase!r}")
    for phase, row in by_phase.items():
        description = " | ".join(row)
        if phase == "Final validator" and status == "VERIFYING":
            continue
        timestamp = row[0]
        result = row[3]
        detail = row[4]
        if not valid_utc_timestamp(timestamp):
            gate.error("EVIDENCE", f"command/result row has no timestamp: {description}")
        if result.upper() in NOT_APPLICABLE_RESULTS:
            if phase != "Docker checks":
                gate.error("EVIDENCE", f"mandatory command cannot be not applicable: {description}")
        elif not passing_command_result(result):
            gate.error("EVIDENCE", f"command/result row is not passing: {description}")
        if unresolved(detail):
            gate.error("EVIDENCE", f"command/result row has no evidence: {description}")


def attempt_rows(log_text: str, gate: Gate) -> list[tuple[str, ...]]:
    rows: list[tuple[str, ...]] = []
    section = section_text(log_text, "## Attempts")
    if not section:
        gate.error("ATTEMPTS", "RUN_LOG.md is missing ## Attempts")
        return rows
    for line in section.splitlines():
        row = tuple(split_table_row(line))
        if not row or is_separator_row(row) or row[0].lower() == "attempt":
            continue
        if len(row) != 5:
            gate.error("ATTEMPTS", f"malformed attempt row: {row!r}")
            continue
        rows.append(row)
    return rows


def validate_finish_attempts(log_text: str, status: str, gate: Gate) -> None:
    rows = attempt_rows(log_text, gate)
    if not rows:
        gate.error("ATTEMPTS", "RUN_LOG.md has no attempt rows")
        return

    open_indexes: list[int] = []
    for index, row in enumerate(rows, start=1):
        attempt, started, ended, result, reason = row
        if attempt != str(index):
            gate.error(
                "ATTEMPTS",
                f"attempt numbers must be consecutive from 1; expected {index}, found {attempt!r}",
            )
        if not valid_utc_timestamp(started):
            gate.error("ATTEMPTS", f"attempt {attempt} has invalid start timestamp {started!r}")
        result_upper = result.upper()
        if result_upper == "IN PROGRESS":
            open_indexes.append(index - 1)
            if ended:
                gate.error("ATTEMPTS", f"in-progress attempt {attempt} must not have an end time")
        else:
            if not valid_utc_timestamp(ended):
                gate.error("ATTEMPTS", f"closed attempt {attempt} has invalid end timestamp {ended!r}")
            elif valid_utc_timestamp(started):
                started_at = datetime.strptime(started, "%Y-%m-%dT%H:%M:%SZ")
                ended_at = datetime.strptime(ended, "%Y-%m-%dT%H:%M:%SZ")
                if ended_at < started_at:
                    gate.error("ATTEMPTS", f"attempt {attempt} ends before it starts")
            if unresolved(result):
                gate.error("ATTEMPTS", f"closed attempt {attempt} has no final result")
        if unresolved(reason):
            gate.error("ATTEMPTS", f"attempt {attempt} has no reason or next action")

    if status == "COMPLETE":
        if open_indexes:
            gate.error("ATTEMPTS", "a COMPLETE run may not contain an IN PROGRESS attempt")
        if rows[-1][3].upper() != "COMPLETE":
            gate.error("ATTEMPTS", "the final attempt of a COMPLETE run must be COMPLETE")
    else:
        if len(open_indexes) != 1:
            gate.error("ATTEMPTS", "finish-run requires exactly one IN PROGRESS attempt")
        elif open_indexes[0] != len(rows) - 1:
            gate.error("ATTEMPTS", "only the final attempt may be IN PROGRESS")


def validate_log_evidence(
    plan: Plan,
    log_text: str,
    fields: dict[str, str],
    preserved_ids: set[str],
    gate: Gate,
) -> None:
    evidence = evidence_rows(log_text, gate)
    validate_managed_log_evidence(plan, log_text, gate)

    dispositions = {row[1]: row[2].upper() for row in plan.requirements}
    expected_evidence_ids = plan.requirement_ids | plan.test_ids | preserved_ids
    for identifier in sorted(set(evidence) - expected_evidence_ids):
        gate.error("EVIDENCE", f"RUN_LOG.md has evidence for unknown ID {identifier}")
    for requirement_id, disposition in sorted(dispositions.items()):
        if requirement_id not in evidence:
            gate.error("EVIDENCE", f"missing requirement evidence for {requirement_id}")
            continue
        result, detail = evidence[requirement_id]
        allowed = PASS_RESULTS
        if disposition in {"DEFERRED", "OUT OF SCOPE"}:
            allowed = PASS_RESULTS | NOT_APPLICABLE_RESULTS
        if result not in allowed:
            gate.error("EVIDENCE", f"{requirement_id} has non-final result {result!r}")
        if unresolved(detail):
            gate.error("EVIDENCE", f"{requirement_id} has no usable evidence/explanation")

    for row in plan.tests:
        test_id = row[1]
        if test_id not in evidence:
            gate.error("EVIDENCE", f"missing acceptance-test evidence for {test_id}")
            continue
        result, detail = evidence[test_id]
        referenced = set(re.findall(r"(?:F|D)-\d{3}", row[2]))
        all_deferred = bool(referenced) and all(
            dispositions.get(item) in {"DEFERRED", "OUT OF SCOPE"} for item in referenced
        )
        allowed = PASS_RESULTS | (NOT_APPLICABLE_RESULTS if all_deferred else set())
        if result not in allowed:
            gate.error("EVIDENCE", f"{test_id} has non-passing result {result!r}")
        if unresolved(detail):
            gate.error("EVIDENCE", f"{test_id} has no command/result evidence")

    approved_exceptions = {row[1] for row in plan.exceptions if row[1] != "NONE"}
    for preserved_id in sorted(preserved_ids - approved_exceptions):
        if preserved_id not in evidence:
            gate.error("EVIDENCE", f"missing preserved-behaviour evidence for {preserved_id}")
            continue
        result, detail = evidence[preserved_id]
        if result not in PASS_RESULTS:
            gate.error("EVIDENCE", f"{preserved_id} has non-passing result {result!r}")
        if unresolved(detail):
            gate.error("EVIDENCE", f"{preserved_id} has no regression evidence")

    status = run_log_field(fields, "status").upper()
    validate_command_log(log_text, status, gate)
    validate_finish_attempts(log_text, status, gate)

    for name in (
        "Implementation checkout",
        "Final Git status summary",
        "Current CLI capability summary",
    ):
        if unresolved(fields.get(name, "")):
            gate.error("EVIDENCE", f"completion record has no {name!r}")

    implementation_commit = run_log_field(fields, "implementation_commit").lower()
    if not FULL_SHA_RE.fullmatch(implementation_commit):
        gate.error("EVIDENCE", "CLI implementation commit must be one full SHA")
    elif not object_is_commit(CLI_ROOT, implementation_commit):
        gate.error("EVIDENCE", "CLI implementation commit is not present in this repository")


def validate_managed_log_evidence(plan: Plan, log_text: str, gate: Gate) -> None:
    rows: dict[str, tuple[str, ...]] = {}
    for line in section_text(log_text, "## Managed-file results").splitlines():
        row = tuple(split_table_row(line))
        if not row or is_separator_row(row) or row[0].lower() == "planned path or scope":
            continue
        if len(row) != 4:
            gate.error("EVIDENCE", f"malformed managed-file evidence row: {row!r}")
            continue
        if row[0] in rows:
            gate.error("EVIDENCE", f"duplicate managed-file evidence for {row[0]}")
            continue
        rows[row[0]] = row
    planned = {row[0]: row for row in plan.managed}
    for scope in sorted(set(planned) - set(rows)):
        gate.error("EVIDENCE", f"missing managed-file evidence for {scope}")
    for scope in sorted(set(rows) - set(planned)):
        gate.error("EVIDENCE", f"managed-file evidence contains unplanned scope {scope}")
    for scope in sorted(set(rows) & set(planned)):
        row = rows[scope]
        gate.require(
            row[1].upper() == planned[scope][1].upper(),
            "EVIDENCE",
            f"managed-file logged action differs from PLAN.md for {scope}",
        )
        if not passing_command_result(row[2]):
            gate.error("EVIDENCE", f"managed-file result is not PASS for {scope}")
        if unresolved(row[3]):
            gate.error("EVIDENCE", f"managed-file evidence is empty for {scope}")


# === 5. CHECK-RUN AND FINISH-RUN ORCHESTRATION ===
# Combines the shared gates and records a successful final transition to COMPLETE.

# --- RUN COMPLETION AND SHARED ORCHESTRATION ---
# Runs shared final checks and safely records a successful run as COMPLETE.


def append_to_section(text: str, heading: str, line: str, gate: Gate) -> str:
    """Append one line to a unique Markdown section."""

    pattern = re.compile(rf"^{re.escape(heading)}\s*$", re.MULTILINE)
    matches = list(pattern.finditer(text))
    if len(matches) != 1:
        gate.error("RUN_LOG", f"expected one {heading!r} section; found {len(matches)}")
        return text
    start = matches[0].end()
    next_heading = re.search(r"^##\s+", text[start:], re.MULTILINE)
    end = start + next_heading.start() if next_heading else len(text)
    body = text[start:end].rstrip()
    replacement = f"\n{body}\n{line}\n\n"
    return text[:start] + replacement + text[end:].lstrip("\r\n")


def record_final_validator_row(text: str, timestamp: str, command: str, gate: Gate) -> str:
    lines = text.splitlines()
    found = 0
    for index, line in enumerate(lines):
        cells = split_table_row(line)
        if len(cells) == 5 and cells[2] == "Final validator":
            found += 1
            lines[index] = (
                f"| {timestamp} | Finish | Final validator | `PASS (exit 0)` | "
                f"`{command}`; all finish-run gates passed; run closed. |"
            )
    if found != 1:
        gate.error("RUN_LOG", f"expected one Final validator command row; found {found}")
    return "\n".join(lines) + ("\n" if text.endswith(("\n", "\r")) else "")


def close_current_attempt(text: str, timestamp: str, gate: Gate) -> str:
    lines = text.splitlines()
    in_attempts = False
    open_rows: list[tuple[int, list[str]]] = []
    for index, line in enumerate(lines):
        if line.strip() == "## Attempts":
            in_attempts = True
            continue
        if in_attempts and re.match(r"^##\s+", line):
            break
        if not in_attempts:
            continue
        row = split_table_row(line)
        if len(row) == 5 and row[0].isdigit() and row[3].upper() == "IN PROGRESS":
            open_rows.append((index, row))
    if len(open_rows) != 1:
        gate.error(
            "ATTEMPTS",
            f"expected one IN PROGRESS attempt to close; found {len(open_rows)}",
        )
        return text
    index, row = open_rows[0]
    lines[index] = f"| `{row[0]}` | {row[1]} | {timestamp} | `COMPLETE` | `finish-run` passed every gate. |"
    return "\n".join(lines) + ("\n" if text.endswith(("\n", "\r")) else "")


def complete_run_log(run_dir: Path, api_repo: str, text: str, gate: Gate) -> None:
    timestamp = datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
    run_relative = safe_relative(run_dir)
    api_display = str(Path(api_repo).expanduser().resolve()).replace("\\", "/")
    command = (
        "python -B scripts/evaluation_api_sync/validate_sync.py finish-run "
        f'--run-dir "{run_relative}" --api-repo "{api_display}"'
    )

    updated = replace_run_log_field(text, "status", "COMPLETE", gate)
    for name, value in (
        ("Verification completed, UTC", timestamp),
        ("Final validator command and exit code", f"{command} (exit 0)"),
        ("Final status", "COMPLETE"),
    ):
        updated = replace_log_field(updated, name, value, gate)
    updated = record_final_validator_row(updated, timestamp, command, gate)
    updated = close_current_attempt(updated, timestamp, gate)
    updated = append_to_section(
        updated,
        "## Status history",
        f"| {timestamp} | `VERIFYING` | `COMPLETE` | `finish-run` passed every gate. |",
        gate,
    )
    if gate.errors:
        return

    log_path = run_dir / "RUN_LOG.md"
    temporary = run_dir / f".RUN_LOG.md.{uuid.uuid4().hex}.tmp"
    try:
        temporary.write_text(updated, encoding="utf-8", newline="\n")
        os.replace(temporary, log_path)
    except OSError as exc:
        gate.error("RUN_LOG", f"could not record successful finish atomically: {exc}")
        try:
            temporary.unlink(missing_ok=True)
        except OSError:
            pass


def check_run_common(
    run_dir_arg: str, api_repo: str, stage: str
) -> tuple[Gate, Plan | None, dict[str, str], str | None, RepoPins | None]:
    gate = Gate(stage)
    run_dir = resolve_run_dir(run_dir_arg, gate)
    if run_dir is None:
        return gate, None, {}, None, None
    plan, fields, log_text = validate_run_records(run_dir, gate)
    if plan is None:
        return gate, None, fields, log_text, None
    validate_draft_readiness(plan, gate, require_approval=True, current_run=run_dir)
    pins = validate_pins(plan, api_repo, gate, require_current_main=False)
    if pins is not None:
        validate_managed_decisions(plan, pins, gate)
        validate_progress_checkout(pins, gate)
        paths = changed_paths(pins.cli_base, gate)
        validate_changed_scope(paths, plan, run_dir, gate)
        validate_artifacts(paths, gate)
        validate_ignored_risks(gate)
        validate_exact_mirrors(pins, gate)
    return gate, plan, fields, log_text, pins


# === 6. TOP-LEVEL COMMAND TASKS AND CLI ===
# The five command handlers below are the entry points summarized in the map above.

# --- COMMAND HANDLERS ---
# Implements what each lifecycle command does after its arguments have been read.


def run_review() -> int:
    gate = Gate("review")
    structural_review(gate)
    return gate.finish()


def run_validate_draft(api_repo: str) -> int:
    gate = Gate("validate-draft")
    structural_review(gate)
    draft_path = resolve_draft(gate)
    plan = parse_plan(draft_path, gate) if draft_path else None
    if plan is not None:
        readme = read_text(README_PATH, gate, "README") or ""
        validate_plan_ids(plan, preserved_ids_from_readme(readme, gate), gate)
        validate_draft_readiness(plan, gate, require_approval=False)
        pins = validate_pins(plan, api_repo, gate, require_current_main=True)
        if pins is not None:
            validate_api_core_inventory(pins, gate)
            validate_managed_decisions(plan, pins, gate)
    return gate.finish()


def run_start(api_repo: str, run_id_arg: str | None) -> int:
    gate = Gate("start-run")
    structural_review(gate)
    draft_path = resolve_draft(gate)
    plan = parse_plan(draft_path, gate) if draft_path else None
    run_id: str | None = None
    pins: RepoPins | None = None
    if plan is not None:
        readme = read_text(README_PATH, gate, "README") or ""
        validate_plan_ids(plan, preserved_ids_from_readme(readme, gate), gate)
        validate_draft_readiness(plan, gate, require_approval=True)
        pins = validate_pins(plan, api_repo, gate, require_current_main=True)
        if pins is not None:
            validate_api_core_inventory(pins, gate)
            validate_managed_decisions(plan, pins, gate)
            validate_start_checkout(pins, gate)
        run_id = safe_run_id(run_id_arg or plan.fields.get("Run ID", ""), gate)
    if gate.errors or plan is None or run_id is None:
        return gate.finish()
    lock_path = acquire_start_lock(gate)
    if lock_path is None:
        return gate.finish()
    created: Path | None = None
    try:
        active = active_run_directories(gate)
        if active:
            gate.error(
                "START_RUN",
                "another run is active: " + ", ".join(safe_relative(path) for path in active),
            )
        if not gate.errors:
            created = create_run(plan, run_id, gate)
    finally:
        release_start_lock(lock_path, gate)
    result = gate.finish()
    if result == 0 and created is not None:
        print(f"CREATED: {safe_relative(created)}")
    return result


def run_check(run_dir: str, api_repo: str) -> int:
    gate, _, _, _, _ = check_run_common(run_dir, api_repo, "check-run")
    return gate.finish()


def run_finish(run_dir: str, api_repo: str) -> int:
    gate, plan, fields, log_text, pins = check_run_common(run_dir, api_repo, "finish-run")
    status = run_log_field(fields, "status").upper()
    gate.require(
        status in {"VERIFYING", "COMPLETE"},
        "STATUS",
        "finish-run requires RUN_LOG.md status VERIFYING (or an already COMPLETE run)",
    )
    if plan is not None and log_text is not None:
        readme = read_text(README_PATH, gate, "README") or ""
        validate_log_evidence(plan, log_text, fields, preserved_ids_from_readme(readme, gate), gate)
    resolved = resolve_run_dir(run_dir, gate) if pins is not None else None
    if pins is not None and resolved is not None:
        validate_finish_checkout(pins, fields, resolved, gate)
    if status == "COMPLETE":
        for name in (
            "Verification completed, UTC",
            "Final validator command and exit code",
            "Final status",
        ):
            if unresolved(fields.get(name, "")):
                gate.error("EVIDENCE", f"completed run has no final {name!r}")
    if gate.errors:
        return gate.finish()
    if status == "VERIFYING" and log_text is not None and resolved is not None:
        complete_run_log(resolved, api_repo, log_text, gate)
    result = gate.finish()
    if result == 0 and status == "VERIFYING":
        print("UPDATED: RUN_LOG.md status is COMPLETE")
    return result


# --- COMMAND-LINE INTERFACE ---
# Defines the available commands and sends each command to the correct handler above.


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)

    commands.add_parser("review", help="check the reusable files and draft structure")

    draft = commands.add_parser("validate-draft", help="read-only check of BATCH_FEATURES_DRAFT.md")
    draft.add_argument("--api-repo", required=True, help="Evaluation API repository root")

    start = commands.add_parser(
        "start-run",
        help="validate approval and create a run from BATCH_FEATURES_DRAFT.md",
    )
    start.add_argument("--api-repo", required=True, help="Evaluation API repository root")
    start.add_argument("--run-id", help="safe run identifier; defaults to the plan Run ID")

    check = commands.add_parser("check-run", help="verify a started run and working changes")
    check.add_argument(
        "--run-dir",
        "--run",
        dest="run_dir",
        required=True,
        help="direct child of the runs directory",
    )
    check.add_argument("--api-repo", required=True, help="Evaluation API repository root")

    finish = commands.add_parser("finish-run", help="verify final evidence, then record COMPLETE on success")
    finish.add_argument(
        "--run-dir",
        "--run",
        dest="run_dir",
        required=True,
        help="direct child of the runs directory",
    )
    finish.add_argument("--api-repo", required=True, help="Evaluation API repository root")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "review":
        return run_review()
    if args.command == "validate-draft":
        return run_validate_draft(args.api_repo)
    if args.command == "start-run":
        return run_start(args.api_repo, args.run_id)
    if args.command == "check-run":
        return run_check(args.run_dir, args.api_repo)
    if args.command == "finish-run":
        return run_finish(args.run_dir, args.api_repo)
    raise AssertionError(f"unhandled command {args.command}")


if __name__ == "__main__":
    raise SystemExit(main())
