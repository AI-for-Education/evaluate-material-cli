# Evaluation API to CLI synchronization

```mermaid
flowchart TD
    A["Edit batch_feature_updates/<br/>BATCH_FEATURES_DRAFT.md<br/>Proposed work; no lock"] --> B["review"]
    B -->|Pass| C["validate-draft"]
    B -->|Fail| R["Correct the reported draft,<br/>repository, or record issue"]
    C -->|Pass| D["Human approval"]
    C -->|Fail| R

    D --> E["start-run<br/>Copy approved draft to PLAN.md<br/>Create PLAN.sha256 and RUN_LOG.md"]
    E -->|Cannot start| R
    E -->|Run created| F["IMPLEMENTING"]

    F --> G["Synchronize and integrate<br/>Run check-run at checkpoints"]
    G -->|More work| F
    G -->|Ready| H["VERIFYING"]
    G -->|Blocked or failed;<br/>record reason and status| S["STOPPED"]

    H --> I["Run required tests<br/>Record all evidence"]
    I --> J["finish-run"]
    J -->|Pass| K["COMPLETE"]
    J -->|Fail; record reason and status| S

    S -->|Retry implementation| F
    S -->|Retry verification| H
    S -->|Revise plan or target| X["SUPERSEDED"]
    X --> A
    R --> B
```

In this runbook, **the draft** means `batch_feature_updates/BATCH_FEATURES_DRAFT.md`. It is the editable proposed plan for work that has not started. It is not a run, and it has no plan checksum or lock.

This is the single authoritative runbook for bringing approved behaviour from Evaluation API into Evaluate Material CLI. It explains the scope, preserved CLI behaviour, workflow, safety checks, and run records.

The process has two deliberately separate places:

- `batch_feature_updates/` contains the reusable draft template and the default editable proposal for work that has **not started**.
- `runs/` contains the reusable run-log template and generated records for work that **has started**, including active, stopped, superseded, and completed work.

There are no separate `to_work_on`, `completed`, or `stopped` run directories. A real run folder never moves. Its state is recorded in `RUN_LOG.md`.

## Lean file layout

```text
scripts/evaluation_api_sync/
|-- README.md
|-- validate_sync.py
|-- batch_feature_updates/
|   |-- BATCH_FEATURES_TEMPLATE.md
|   `-- BATCH_FEATURES_DRAFT.md
`-- runs/
    |-- RUN_LOG_TEMPLATE.md
    `-- YYYY-MM-DDTHH-mm-ss.ffffffZ_<run-id>/
        |-- PLAN.md
        |-- PLAN.sha256
        `-- RUN_LOG.md
```

| File | One job |
| --- | --- |
| `README.md` | The authoritative reusable instructions and safety rules. |
| `validate_sync.py` | The executable sanity checks for drafts, started runs, repository pins, scope, mirrors, and completion evidence. |
| `batch_feature_updates/BATCH_FEATURES_TEMPLATE.md` | The blank reusable shape for a future proposed update. |
| `batch_feature_updates/BATCH_FEATURES_DRAFT.md` | The stable default filename for the current editable proposal; it is not active work yet. |
| `runs/RUN_LOG_TEMPLATE.md` | The reusable structure used to generate and prepopulate a real run's log. |
| `runs/<timestamp>_<run-id>/PLAN.md` | The generated snapshot of the approved draft; treat it as read-only. |
| `runs/<timestamp>_<run-id>/PLAN.sha256` | The generated checksum used to detect ordinary accidental edits to `PLAN.md`; it is not tamper-proof. |
| `runs/<timestamp>_<run-id>/RUN_LOG.md` | The generated, mutable record of status, commands, results, and evidence. |
| `tests/test_validate_sync.py` | Focused regression tests for the validator's parsing and safety rules. |

The three run-record files (`PLAN.md`, `PLAN.sha256`, and `RUN_LOG.md`) are generated only when a run starts. They belong only to that run and are not additional human planning inputs or reusable process documents.

## Drafts, real runs, and locking

`BATCH_FEATURES_TEMPLATE.md` is the reusable blank structure. `BATCH_FEATURES_DRAFT.md` is the editable proposed update. Editing or validating the draft does not start work and does not create a lock.

Immediately before real implementation starts, a human fills these fields in the draft:

```text
Approved for execution by:
Approved at, UTC:
```

This is ordinary human approval, not a cryptographic signature. The `start-run` command then:

1. validates the approved draft and pinned repositories;
2. creates one timestamped folder under `runs/`;
3. copies the approved draft to `PLAN.md`, which must then be treated as read-only;
4. writes `PLAN.sha256` as a consistency check for ordinary accidental edits; and
5. creates `RUN_LOG.md` with status `IMPLEMENTING`.

`PLAN.md` is not a second form for humans to fill in; it is the generated approved snapshot. `PLAN.sha256` is not another plan; it is a generated consistency checksum. The validator fails when `PLAN.md` no longer matches the recorded checksum, which catches ordinary accidental edits. Because the plan and checksum live together and approval is not signed, this is a workflow lock, not cryptographic or tamper-proof protection. Nothing is locked during process setup or ordinary draft review. After `start-run`, never edit `PLAN.md`; commands, results, checkmarks, evidence, failures, and decisions go in `RUN_LOG.md`.

The default draft is no longer authoritative after a run starts; the run's locked `PLAN.md` is authoritative. Keep the stable `BATCH_FEATURES_DRAFT.md` filename. After the run folder, plan copy, and checksum are verified, its contents may be reset from the template for the next proposed update.

## Synchronization modes

`INITIAL_FULL_SYNC` is the first real synchronization when no trustworthy previous synchronized API commit is recorded. It is not another name for setting up these instructions.

For `INITIAL_FULL_SYNC`, record the previous run as `NONE`, the previous API target as `UNKNOWN`, and compare the entire managed file set. For every later `INCREMENTAL` synchronization, explicitly name the latest `COMPLETE` run, use its API target as the previous target, and review the full commit range from that target to the new target.

`INITIAL_FULL_SYNC` and `INCREMENTAL` are values in the draft's `Sync mode` field, not filenames. The stable filename remains `BATCH_FEATURES_DRAFT.md` for either mode. No run exists until `start-run` creates its folder.

## Trusted sources and pinned commits

| Repository | Trusted identity | Authoritative ref |
| --- | --- | --- |
| Evaluation API | `github.com/Fab-Inc/evaluation-api` | fetched `origin/main` |
| Evaluate Material CLI | `github.com/AI-for-Education/evaluate-material-cli` | approved local branch recorded in the plan |

HTTPS and SSH remotes are both acceptable when they resolve to these identities.

The validator can prove what the local API `origin/main` and named local CLI branch contain, but it cannot prove that a network fetch was recent. The operator must fetch the API immediately before `validate-draft` and again immediately before `start-run`. Both commands require the API SHA to equal fetched API `origin/main` and the CLI base SHA to equal the exact head of the plan's named local branch.

At the start of a real review:

1. Fetch or freshly clone both trusted repositories and check out the approved local CLI base branch.
2. Resolve the proposed API target to the full SHA of fetched API `origin/main`.
3. Record the local CLI base branch name and resolve its exact full head SHA.
4. Read API files from that pinned commit or a clean dedicated checkout at that commit.

Never copy from whichever local branch happens to be open. The approved full SHAs stay fixed after the run starts even if either `main` branch advances.

The reusable process files (`README.md`, `validate_sync.py`, `BATCH_FEATURES_TEMPLATE.md`, `RUN_LOG_TEMPLATE.md`, and `tests/test_validate_sync.py`) must already be committed in the pinned CLI base commit. `start-run` rejects a locally modified process definition; only the unlocked `BATCH_FEATURES_DRAFT.md` may differ before execution begins.

## Synchronization scope

### Exact mirrors

| Evaluation API source | CLI destination |
| --- | --- |
| `rubrics/` | `rubrics/` |
| `src/llm_evaluations/base_scorer.py` | `src/evaluate_material_cli/base_scorer.py` |
| `src/llm_evaluations/criteria.py` | `src/evaluate_material_cli/criteria.py` |
| `src/llm_evaluations/score_calculator.py` | `src/evaluate_material_cli/score_calculator.py` |
| `custom_models.yaml` | `custom_models.yaml` |
| `supported_models.yaml` | `supported_models.yaml` |

For every exact mirror:

- copy files newly present upstream;
- completely replace changed files;
- delete destination files removed upstream;
- leave identical files unchanged; and
- never merge selected lines into a mirrored file.

The expected API shared-module inventory is the three modules above plus `src/llm_evaluations/__init__.py`. The CLI keeps its own `__init__.py`. `validate-draft` and `start-run` check this inventory before work starts. A new, removed, or renamed upstream core module stops the run for human review before the managed scope changes. A planned deletion of another mapped source, such as a model-configuration file, is valid only after its CLI destination is also deleted.

### Adapted upstream tests

Treat these as behavioural sources, not byte-for-byte mirrors:

- `tests/test_base_scorer.py`
- `tests/test_criteria.py`
- `tests/test_score_calculator.py`
- required fixtures from `tests/conftest.py`

Adapt only package imports, resource paths, and CLI-specific setup. Preserve upstream behavioural assertions unless the locked plan explicitly records an intended difference.

### CLI-owned files

Preserve these unless the locked plan explicitly changes them:

- `src/evaluate_material_cli/cmd.py`
- `src/evaluate_material_cli/runner.py`
- `src/evaluate_material_cli/__init__.py`
- `tests/test_cmd.py` and `tests/test_runner.py`
- `pyproject.toml`, `uv.lock`, and package-data configuration
- `Dockerfile`
- root CLI documentation

Approved integration work may change these files, but never copy them wholesale from the API.

Every draft contains an **Approved implementation paths** table. A trailing `/` approves that directory tree; every other row approves one exact repository-root file. The locked plan narrows the validator's fixed safety ceiling and cannot expand it. During `check-run` and `finish-run`, every implementation change must pass both checks.

### Excluded API code

Do not copy API routes, HTTP upload handling, authentication, email, sessions, web jobs, SSE, worker lifecycle code, service storage, cloud deployment configuration, generated evaluation outputs, input PDFs, or prototype scripts as production CLI modules.

Deleting an upstream-owned mirror is different from deleting user-facing CLI behaviour. An upstream deletion is applied only after it is recorded in the locked plan. User-facing behaviour remains unless the plan names its stable ID and explicitly approves the change.

## CLI behaviour preserved by default

Every item below remains required unless the locked plan names its ID, explains the intended change or removal, and provides an acceptance test.

| ID | Behaviour to preserve |
| --- | --- |
| `CLI-001` | Calling the CLI without a subcommand shows help. |
| `CLI-002` | `run-one`, `run-batch`, and `run-from-config` remain available. |
| `CLI-003` | A single run requires an existing PDF and an explicitly selected model. |
| `CLI-004` | Missing or invalid required input returns a non-zero exit. |
| `CLI-005` | Users can choose the output directory. |
| `CLI-006` | Users can request overwrite and verbose or quiet progress. |
| `CLI-007` | Optional document context remains available and distinct from country context. |
| `BATCH-001` | Folder mode selects files with a configurable glob. |
| `BATCH-002` | A missing input directory, empty model list, or no matching files is rejected. |
| `BATCH-003` | Explicit models evaluate every selected PDF/model pair in deterministic order. |
| `BATCH-004` | Per-evaluation progress and final outcome totals are shown. |
| `BATCH-005` | One item failing does not erase successful results already written. |
| `RESULT-001` | Machine-readable JSON includes raw sections, scores, material, model, and evaluation time. |
| `RESULT-002` | A guarded evaluation or scoring exception produces a machine-readable error result. |
| `RESULT-003` | Explicit overwrite remains available. |
| `RESULT-004` | Skip/resume is currently filename-based (`<PDF-stem>_<safe-model>.json`): without overwrite, a readable result containing `sections` and no top-level `error` is skipped. Stronger identity, incomplete-result, and retry semantics are planned in `BATCH_FEATURES_DRAFT.md`. |
| `CONFIG-001` | `run-from-config` accepts JSON and YAML for single and batch modes. |
| `CONFIG-002` | Configured model page limits are checked before a model call. |
| `CONFIG-003` | API web, authentication, storage, and deployment dependencies stay outside the CLI. |

Add a new stable ID after a completed run proves new long-term behaviour. Never reuse an old ID for a different meaning.

## Validator commands

These commands are lifecycle gates, not evaluation features:

```text
python scripts/evaluation_api_sync/validate_sync.py review
python scripts/evaluation_api_sync/validate_sync.py validate-draft --api-repo "<API_REPO>"
python scripts/evaluation_api_sync/validate_sync.py start-run --api-repo "<API_REPO>"
python scripts/evaluation_api_sync/validate_sync.py check-run --run "<RUN_FOLDER>" --api-repo "<API_REPO>"
python scripts/evaluation_api_sync/validate_sync.py finish-run --run "<RUN_FOLDER>" --api-repo "<API_REPO>"
```

- `review` checks the exact folder layout, reusable files, both templates, default draft structure and IDs, existing run-record shape and plan hashes, and forbidden symlinks. It creates no lock or run.
- `validate-draft` checks an editable proposal and pinned sources. It is read-only and may be repeated.
- `start-run` is the explicit boundary where approved real work begins. It creates the run folder, locked plan, checksum, and log.
- `check-run` verifies run-record integrity, the plan checksum, repository identities, plan-approved changed paths, risky ignored artifacts, unsafe changed files, and exact mirrors during implementation or verification.
- `finish-run` performs the complete evidence check. It reads results only from each table's named result column, requires the completion summaries and one open attempt, then closes that attempt and changes the run status to `COMPLETE`.

`validate-draft` and `start-run` always use `batch_feature_updates/BATCH_FEATURES_DRAFT.md`.

Zero means that the machine-checkable part passed. A non-zero exit stops progress to the next phase. Human semantic review and test evidence are still required. The built-in ignored-file check is deliberately focused on risky names and folders; it does not replace the final human review.

## Workflow

### 1. Prepare an unlocked draft

1. Edit the stable `batch_feature_updates/BATCH_FEATURES_DRAFT.md` working file. When beginning a new proposal, reset its contents from `BATCH_FEATURES_TEMPLATE.md` only after the previous started run has safely preserved its locked `PLAN.md`.
2. Fetch and pin API `origin/main`, then record the approved local CLI base branch and its exact head commit.
3. Use `INITIAL_FULL_SYNC` only when no trustworthy previous synchronized API target exists; otherwise use `INCREMENTAL`.
4. Compare all managed paths. For an incremental run, also review every relevant change in the previous-to-target range.
5. Classify every path and discovered behaviour. Resolve all placeholders and all items awaiting human classification.
6. Preserve every stable behaviour ID unless the draft contains an explicit exception and acceptance test.
7. Define exact commands, flags, config keys, outputs, statuses, identity, resume rules, errors, and exit behaviour.
8. List the maximum repository-root files or directory prefixes that implementation may change in **Approved implementation paths**.
9. Run `review` and `validate-draft`. Record useful review notes in the draft while it is still editable.
10. Leave `Approved for execution by:` and `Approved at, UTC:` blank until real implementation is ready to start.

Draft failures are ordinary review feedback. Correct the unlocked draft and rerun validation. They are not stopped runs because no run exists yet.

### 2. Start the real run

1. Confirm the proposed API target still equals freshly fetched API `origin/main` and the CLI base still equals the named local branch head.
2. Have a human fill both approval fields.
3. Run `start-run` once. Do not create the checksum manually.
4. Verify the created folder contains only `PLAN.md`, `PLAN.sha256`, and `RUN_LOG.md`, and that the log starts with `IMPLEMENTING`.
5. Use a dedicated CLI implementation checkout on the named branch whose `HEAD` equals the locked CLI base. Never reset or clean a shared user checkout.
6. Record the full starting Git status, including staged, unstaged, deleted, and untracked paths, in `RUN_LOG.md` before changing non-process files.

Use Windows-safe UTC names with microseconds to avoid collisions: `YYYY-MM-DDTHH-mm-ss.ffffffZ_<run-id>`.

During `start-run` only, the validator creates a transient `runs/.start-run.lock` so two starts cannot create competing runs. It removes the lock when the command exits. It also refuses to start while another run is `IMPLEMENTING` or `VERIFYING`. Draft preparation, `review`, and `validate-draft` create no lock.

### 3. Synchronize and integrate

1. Produce a dry-run listing every managed add, replace, delete, and unchanged path.
2. Stop for an unexpected file, new core module, rename, unsafe path, symlink, or unexplained local divergence.
3. Apply only locked managed-file actions and paths listed in **Approved implementation paths**.
4. Prove exact inventory and content parity for mirrors.
5. Make only approved integration changes to CLI-owned commands, runner, packaging, docs, and tests.
6. Record commands, exit codes, decisions, changed paths, and evidence in `RUN_LOG.md` as work proceeds.
7. Run `check-run` at meaningful checkpoints and before changing the log status to `VERIFYING`.

### 4. Verify

Record each result and exit code in `RUN_LOG.md`.

#### Mirror and semantic checks

- Every rubric YAML loads.
- Composed rubrics include required common and specialist files.
- No duplicate section name or criterion ID exists.
- Evaluation, criteria-loader, and scoring registry keys match.
- Every registered material points to present, loadable files.
- Model configuration files are valid and consistent with model/page-limit behaviour.
- Country and document contexts follow the locked plan and stay independent.
- Output identity, schema, statuses, and resume behaviour follow the locked plan.

#### Tests and artifacts

- Run `pytest tests/test_validate_sync.py` for the synchronization validator itself.
- Run adapted direct tests for base scorer, criteria, and score calculator.
- Run CLI command and runner tests.
- Prove every planned feature and preservation exception with its acceptance test.
- Keep normal testing offline with mocked model calls.
- Build the exact wheel and install it in a fresh environment outside the repository.
- From an unrelated empty directory, prove the installed package imports and loads every material, rubric, and model configuration.
- Verify installed help and material listing.
- While supported, build and start Docker without a live model call.

A real model call requires separate written approval, deliberately supplied credentials, and a known safe PDF. Never record credentials or unnecessary PDF content.

### 5. Finish without moving the folder

Before `finish-run`:

1. Review full Git status and both staged and unstaged diffs.
2. Confirm changed paths match the locked plan and approved scope.
3. Reject generated outputs, real PDFs, credentials, temporary files, unexpected binaries, and unexplained large files. The validator also checks focused high-risk ignored paths while pruning normal dependency and cache folders.
4. Run secret and large-file checks.
5. Record evidence for every requirement and acceptance test in `RUN_LOG.md`.
6. Confirm the installed-artifact and offline smoke gates passed.
7. Confirm `PLAN.sha256` still matches `PLAN.md`.
8. Fill the implementation checkout, implementation commit, final Git status summary, current capability summary, and pull request if any in the completion record.

Run `finish-run`. On success it closes the current attempt, records the final validator result and verification time, and changes the status to `COMPLETE`. Leave the folder where it was created.

`finish-run` changes `RUN_LOG.md` after the implementation commit has been verified. Commit that completed run record and incorporate it into CLI `main` before preparing the next synchronization. The next run must pin a CLI base branch that contains the previous completed run folder; `start-run` rejects leftover changes outside `BATCH_FEATURES_DRAFT.md`.

The API target from the latest `COMPLETE` run becomes the previous API target for the next incremental draft.

## Run statuses and recovery

`RUN_LOG.md` uses exactly these statuses:

- `IMPLEMENTING`: real, approved code work is in progress.
- `VERIFYING`: implementation is ready for required verification.
- `STOPPED`: work cannot continue under the current conditions; the log states why and what decision is needed.
- `COMPLETE`: all required gates passed and final evidence is recorded.
- `SUPERSEDED`: this run has been replaced by a newly approved plan or target.

If an implementation or verification gate fails:

1. record the command, exit code, reason, and next action;
2. set the status to `STOPPED`;
3. preserve the run folder, plan, checksum, log, checkout, and partial work; and
4. never reset, clean, delete, or force-remove work automatically.

A human may then choose:

- `RETRY`: keep the same run folder and locked plan, append a new row to the log's Attempts table, and return to `IMPLEMENTING` or `VERIFYING`;
- `REVISE PLAN`: mark the old run `SUPERSEDED`, prepare a new unlocked draft, approve it, and start a new run;
- `SUPERSEDE`: use when the pinned target or overall approach is replaced, with the replacement run linked in the old log; or
- `ABANDON`: leave the run `STOPPED` with the reason recorded.

Status replaces the old practice of moving records between `to_work_on`, `completed`, and `stopped` folders. Git history and the unchanged run path preserve the record.
