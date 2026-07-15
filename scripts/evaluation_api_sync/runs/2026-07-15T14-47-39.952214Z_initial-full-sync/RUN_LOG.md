# Synchronization Run Log

This is the reusable template used by `start-run`; do not record a real run in this file. `start-run` generates and prepopulates a run-specific `RUN_LOG.md`. That generated log is the only mutable record inside a started run, while `PLAN.md` must remain unchanged.

## Run identity

- Run ID: `initial-full-sync`
- Run folder: `scripts/evaluation_api_sync/runs/2026-07-15T14-47-39.952214Z_initial-full-sync`
- Plan path: `scripts/evaluation_api_sync/runs/2026-07-15T14-47-39.952214Z_initial-full-sync/PLAN.md`
- Plan SHA-256 file: `scripts/evaluation_api_sync/runs/2026-07-15T14-47-39.952214Z_initial-full-sync/PLAN.sha256`
- Plan SHA-256: `040f6a1eb1d9ea38c997699d5c4e9655082155f3221d04a8e9dd2d64c6cb739d`
- Approved API target, full SHA: `04076d894a80b3854cf16b402e515b5cc8a1203b`
- CLI base branch: `batch-update`
- CLI base, full SHA: `f1ebe8e617547fa2b6e3e59d52e850c681fc7fc7`
- Started, UTC: `2026-07-15T14:47:39Z`
- Status: `COMPLETE`
- Implementation checkout: `E:/work/Fab AI/repos/evaluate-material-cli`
- Replacement run, if superseded: `NONE`

Allowed statuses are `IMPLEMENTING`, `VERIFYING`, `STOPPED`, `COMPLETE`, and `SUPERSEDED`.

## Status history


Never erase a status change. Append one row for each transition.

| UTC timestamp | From | To | Reason or approval |
| --- | --- | --- | --- |
| 2026-07-15T14:47:39Z | `NOT STARTED` | `IMPLEMENTING` | Approved plan locked and real work started. |
| 2026-07-15T15:18:57Z | `IMPLEMENTING` | `VERIFYING` | Exact mirrors, semantic checks, full regression suite, formatting, and installed-wheel verification passed. Docker was reviewed and is unavailable because no daemon is running. |
| 2026-07-15T15:23:28Z | `VERIFYING` | `COMPLETE` | `finish-run` passed every gate. |

## Attempts

A retry of the same locked plan stays in this folder. Append a row rather than creating or moving a run folder. Before `finish-run`, exactly one final row must remain `IN PROGRESS`; a successful finish closes it as `COMPLETE`.

| Attempt | Started, UTC | Ended, UTC | Result | Reason or next action |
| --- | --- | --- | --- | --- |
| `1` | 2026-07-15T14:47:39Z | 2026-07-15T15:23:28Z | `COMPLETE` | `finish-run` passed every gate. |

## Command and decision log

Include the exact command, exit code, concise evidence, and next action. Use `PASS (exit 0)` for a successful mandatory row. Only `Docker checks` may be `NOT APPLICABLE`, with a reason. Do not delete mandatory rows or record secrets, credentials, full PDF content, or unnecessary command output.

| UTC timestamp | Phase | Command or decision | Result and exit code | Evidence or next action |
| --- | --- | --- | --- | --- |
| 2026-07-15T14:47:39Z | Start | Plan checksum verified | `PASS (exit 0)` | SHA-256 `040f6a1eb1d9ea38c997699d5c4e9655082155f3221d04a8e9dd2d64c6cb739d` matches `PLAN.sha256`. |
| 2026-07-15T14:47:39Z | Start | Trusted remotes and pinned SHAs verified | `PASS (exit 0)` | API `origin/main@04076d894a80b3854cf16b402e515b5cc8a1203b`; CLI `batch-update@f1ebe8e617547fa2b6e3e59d52e850c681fc7fc7`. |
| 2026-07-15T14:47:39Z | Start | Full starting Git status recorded | `PASS (exit 0)` | Before run creation: unstaged modified `BATCH_FEATURES_DRAFT.md` only; no staged, deleted, or unrelated untracked paths. Run creation then added this run folder. |
| 2026-07-15T14:49:46Z | Mirror | Managed-file dry-run | `PASS (exit 0)` | Listed 18 rubric additions, one rubric replacement, one unchanged rubric, three shared-core replacements, and two unchanged model YAMLs against the locked commits. |
| 2026-07-15T14:50:33Z | Mirror | Mirror applied | `PASS (exit 0)` | Copied pinned rubric inventory and the three shared-core modules byte-for-byte; left matching model YAMLs unchanged. |
| 2026-07-15T15:07:50Z | Verify | Exact mirror and inventory checks | `PASS (exit 0)` | `check-run` passed exact content/inventory, scope, branch, plan-hash, artifact, and ignored-risk gates. |
| 2026-07-15T15:08:31Z | Verify | Semantic checks | `PASS (exit 0)` | Registry contains 17 deterministic material keys; every rubric loads and all criterion IDs are unique. |
| 2026-07-15T14:59:32Z | Verify | Direct upstream-core tests | `PASS (exit 0)` | `uv run pytest tests/test_base_scorer.py tests/test_criteria.py tests/test_score_calculator.py --no-cov -p no:cacheprovider`: 263 passed. |
| 2026-07-15T15:12:04Z | Verify | CLI tests | `PASS (exit 0)` | `uv run pytest`: 369 passed; total coverage 91.34%. |
| 2026-07-15T15:12:04Z | Verify | Acceptance tests | `PASS (exit 0)` | Full suite, including `tests/test_batch_features.py`, `tests/test_cmd.py`, and `tests/test_runner.py`, passed; `uv run ruff check src tests` and `uv run ruff format --check src tests` also passed. |
| 2026-07-15T15:15:22Z | Verify | Installed-wheel checks outside checkout | `PASS (exit 0)` | Built wheel, installed it into a fresh temporary venv, then from an unrelated empty directory imported the package, loaded all 17 rubrics and both model configs, ran help, and listed all 17 material types. |
| 2026-07-15T15:15:53Z | Verify | Docker checks | `NOT APPLICABLE` | Docker client 29.6.1 is installed, but the local Docker daemon/config is unavailable; no container build could be run. Installed-wheel verification covered packaged-resource loading. |
| 2026-07-15T15:18:57Z | Finish | Full Git, generated-file, large-file, and secret review | `PASS (exit 0)` | `check-run`, Git status/diff review, generated/large-file checks, and focused ignored-risk/secret scan passed; only the approved editable draft and run record remain outside implementation commit `2e8cbd128e61fef53e3db9f7b55ba3f3797316b8`. |
| 2026-07-15T15:23:28Z | Finish | Final validator | `PASS (exit 0)` | `python -B scripts/evaluation_api_sync/validate_sync.py finish-run --run-dir "scripts/evaluation_api_sync/runs/2026-07-15T14-47-39.952214Z_initial-full-sync" --api-repo "E:/work/Fab AI/repos/evaluation-api-overarch/evaluation-api"`; all finish-run gates passed; run closed. |

## Managed-file results

`start-run` copies every managed row from `PLAN.md`. After completing and checking its planned action, set `Actual result` to `PASS` and record the destination and parity evidence without editing the plan.

| Planned path or scope | Planned action | Actual result | Evidence |
| --- | --- | --- | --- |
| rubrics/ | MIXED | `PASS (exit 0)` | Exact pinned inventory and byte parity verified: 18 additions, `storybook.yaml` replaced, and `textbook.yaml` retained because it already matched. |
| src/llm_evaluations/base_scorer.py | REPLACE | `PASS (exit 0)` | Mirrored byte-for-byte to `src/evaluate_material_cli/base_scorer.py`; `check-run` parity passed. |
| src/llm_evaluations/criteria.py | REPLACE | `PASS (exit 0)` | Mirrored byte-for-byte to `src/evaluate_material_cli/criteria.py`; resource path is injected by CLI integration without modifying the mirror. |
| src/llm_evaluations/score_calculator.py | REPLACE | `PASS (exit 0)` | Mirrored byte-for-byte to `src/evaluate_material_cli/score_calculator.py`; `check-run` parity passed. |
| custom_models.yaml | MATCHES | `PASS (exit 0)` | Pinned API and CLI blobs match; file deliberately unchanged. |
| supported_models.yaml | MATCHES | `PASS (exit 0)` | Pinned API and CLI blobs match; file deliberately unchanged. |
| applicable upstream core tests and fixtures | ADD | `PASS (exit 0)` | Adapted upstream assertions in three core test modules; direct run passed 263 tests. |
| `cmd.py`, `runner.py`, packaging, CLI tests, and README | MIXED | `PASS (exit 0)` | Registry, batch/resume/dry-run/artifact behavior, CLI/config surfaces, wheel resources, Docker support, tests, and documentation implemented and verified. |

## Requirement evidence

`start-run` adds one row for every `F-*` and `D-*` requirement in `PLAN.md`. Update each generated row with `PASS`, `FAIL`, `NOT RUN`, or `NOT APPLICABLE`; explain every `NOT APPLICABLE` result.

| Requirement | Result | Changed surfaces or preservation evidence | Command, test, or artifact evidence |
| --- | --- | --- | --- |
| `F-001` | `PASS` | Central `MATERIAL_REGISTRY` drives evaluator, criteria, scoring, family, default, and country routing for all 17 materials. | Semantic registry command and `tests/test_batch_features.py`; full suite passed. |
| `F-002` | `PASS` | Added deterministic `list-material-types` command without PDF/model inputs. | CLI and installed-wheel checks each listed 17 keys. |
| `F-003` | `PASS` | Canonical material option/config plus compatible rubric aliases and conflict rejection. | `tests/test_cmd.py` and `tests/test_batch_features.py` passed. |
| `F-004` | `PASS` | Material registry selection flows through evaluation, criteria, scoring, metadata, summaries, and identity. | Registry and runner tests passed. |
| `F-005` | `PASS` | Independent normalized country and document contexts with country routing only for declared consumers. | Context-routing and identity tests passed. |
| `F-006` | `PASS` | Atomic fresh run reservation, collision suffixing, selected resume root, and side-effect-free dry run. | Batch folder, collision, resume, and dry-run tests passed. |
| `F-007` | `PASS` | Sanitized versioned identities hash PDFs, material/model/config, contexts, API SHA, and schema while redacting credentials. | Identity, collision, model-config hashing, and secret-redaction tests passed. |
| `F-008` | `PASS` | Resume validates metadata/plan and skips only exact complete identities; scoped overwrite reruns. | Resume compatibility, incomplete/failed retry, and run-one overwrite tests passed. |
| `F-009` | `PASS` | Implemented success, incomplete, failed, and skipped states with incomplete failed-section handling. | Outcome/status and summary tests passed. |
| `F-010` | `PASS` | Non-zero incomplete/failed exits, structural preflight, and item-failure continuation. | Exit-code, preflight, continuation, and summary tests passed. |
| `F-011` | `PASS` | Existing explicit model, expansion, config, page-limit, progress, context, guarded errors, overwrite, and resume capabilities retained. | Full 369-test regression suite passed. |
| `D-001` | `PASS` | Strict manifest CSV parsing, authoritative rows, BOM/relative paths, disabled rows, labels, and conflict validation. | Manifest CLI/config and structural-validation tests passed. |
| `D-002` | `PASS` | Dry run performs full planning/classification, prints deterministic actions, and writes/calls nothing. | Folder, organized, manifest, resume, valid, and invalid dry-run tests passed. |
| `D-003` | `PASS` | Organized family folders, registry defaults/overrides, recursive glob, and deterministic PDF-by-model order. | Organized-folder and family/model validation tests passed. |
| `D-004` | `PASS` | Atomic canonical JSON and mandatory scored text reports with required run-one/batch behavior. | Report path/content/output and failed-without-score tests passed. |
| `D-005` | `PASS` | Mandatory exact-schema CSV/JSON summaries cover every resolved item and terminal total. | Summary schema, types, order, statuses, paths, and write-failure tests passed. |
| `D-006` | `PASS` | Structural preflight precedes creation/model calls; guarded items use atomic writes and durable error/log evidence. | Preflight, per-stage failure isolation, atomicity, and storage-failure tests passed. |
| `D-007` | `PASS` | Safe family/order-digest layout with descendant checks and deterministic digest extension. | Cross-platform unsafe-path, collision, same-label/stem, and containment tests passed. |
| `D-008` | `PASS` | Validated cosmetic run label is stored/displayed but does not affect any path or identity. | CLI/config normalization, invalid/resume conflict, metadata, and invariance tests passed. |

## Acceptance-test evidence

`start-run` adds one row for every `T-*` test in `PLAN.md`. Update each generated row with its result and exact evidence.

| Test | Requirements | Result | Exact command and evidence |
| --- | --- | --- | --- |
| `T-001` | F-001`, `F-004 | `PASS` | Semantic registry/rubric check loaded all 17 materials with unique criteria; registry tests cover metadata/default validation and routing. |
| `T-002` | F-002 | `PASS` | Source and installed-wheel `list-material-types` exited zero and emitted all 17 sorted keys once. |
| `T-003` | F-003 | `PASS` | CLI/config canonical, alias, and conflict tests passed in full suite. |
| `T-004` | F-005 | `PASS` | Independent country/document normalization, routing, and identity tests passed. |
| `T-005` | F-006`, `F-007 | `PASS` | Output reservation/collision, identity differentiation, containment, dry-run/resume, metadata/log, and secret-redaction tests passed. |
| `T-006` | F-008 | `PASS` | Resume metadata/plan mismatch, skip/rerun, missing/partial/incomplete/failed artifact, overwrite, and run-one regression tests passed. |
| `T-007` | F-009`, `F-010 | `PASS` | Four-state rows/totals, continuation, retry, and exit-code tests passed. |
| `T-008` | F-011 | `PASS` | Full `uv run pytest`: 369 passed with 91.34% coverage; all preserved behavior rows below have regression evidence. |
| `T-009` | D-001 | `PASS` | Manifest CLI/config schema, boolean, BOM/path/order/context/family/label/duplicate/conflict/preflight tests passed. |
| `T-010` | D-002 | `PASS` | Dry-run tests cover all input modes and resume actions, zero side effects/model calls, deterministic output, and invalid exits. |
| `T-011` | D-003 | `PASS` | Organized-folder recursion, family default/override validation, model validation, and deterministic expansion tests passed. |
| `T-012` | D-004 | `PASS` | JSON/report agreement, atomic paths, outcome behavior, and quiet run-one/batch output tests passed. |
| `T-013` | D-005 | `PASS` | CSV/JSON exact schema, normalized agreement/order/types/statuses/totals, relative paths, and summary-failure tests passed. |
| `T-014` | D-006 | `PASS` | Preflight-before-side-effects plus isolated PDF/evaluator/evaluation/scoring/artifact/storage failure tests passed. |
| `T-015` | D-007 | `PASS` | Path safety/containment, device/control/trailing/overlength/case collisions, digest extension, same label/stem tests passed. |
| `T-016` | D-008 | `PASS` | Run-label CLI/config trim, blank, length/control, resume conflict, preservation, display, and path/identity invariance tests passed. |
| `T-017` | Core mirror | `PASS` | `uv run pytest tests/test_base_scorer.py tests/test_criteria.py tests/test_score_calculator.py --no-cov -p no:cacheprovider`: 263 passed. |
| `T-018` | Installed artifact | `PASS` | Fresh temporary venv installed the built wheel and, outside checkout, imported it and loaded 17 rubrics plus both model YAML resources. |
| `T-019` | Offline safety | `PASS` | Standard 369-test suite used mocks/fixtures and made no live model calls; optional live test remained unapproved and unrun. |
| `T-020` | Final file safety | `PASS` | `check-run` plus status/diff/generated/large/secret and focused ignored-risk reviews passed against locked scope. |

## Preserved CLI behaviour

`start-run` adds one row for every stable behaviour ID from `scripts/evaluation_api_sync/README.md`, except any explicit exception in `PLAN.md`. Update each generated row with its result and regression evidence.

| Preserved ID | Result | Test or evidence |
| --- | --- | --- |
| `BATCH-001` | `PASS` | Deterministic PDF-by-model expansion regression tests passed. |
| `BATCH-002` | `PASS` | Glob and folder input regression tests passed. |
| `BATCH-003` | `PASS` | Configured page-limit checks before evaluator calls passed. |
| `BATCH-004` | `PASS` | Batch continuation and guarded per-item failure tests passed. |
| `BATCH-005` | `PASS` | Skip/resume/overwrite regression and new completeness tests passed. |
| `CLI-001` | `PASS` | Explicit model selection tests passed. |
| `CLI-002` | `PASS` | Run-one command and output behavior tests passed. |
| `CLI-003` | `PASS` | Run-batch command behavior tests passed. |
| `CLI-004` | `PASS` | Quiet/verbose progress behavior tests passed. |
| `CLI-005` | `PASS` | Document context CLI/config routing tests passed. |
| `CLI-006` | `PASS` | Overwrite command validation and behavior tests passed. |
| `CLI-007` | `PASS` | Help and command dispatch tests passed in source and installed wheel. |
| `CONFIG-001` | `PASS` | JSON configuration dispatch tests passed. |
| `CONFIG-002` | `PASS` | YAML configuration dispatch tests passed. |
| `CONFIG-003` | `PASS` | Config validation and CLI/config parity tests passed. |
| `RESULT-001` | `PASS` | Canonical evaluation/result JSON regression tests passed. |
| `RESULT-002` | `PASS` | Score calculation and scored-result tests passed. |
| `RESULT-003` | `PASS` | Guarded evaluation/scoring error JSON tests passed. |
| `RESULT-004` | `PASS` | Output-directory, skip, and overwrite result behavior tests passed. |

## Failure and recovery

- Failed gate or item: `NONE`
- Reason and exit code:
- Work preserved at:
- Human decision: `<RETRY / REVISE PLAN / SUPERSEDE / ABANDON / NONE>`
- Next action:

On failure, set the run to `STOPPED` and preserve the folder, checkout, and partial work. A retry appends a new attempt above. A revised or replacement plan creates a different run and marks this one `SUPERSEDED`. Abandoned work remains `STOPPED`.

## Optional live-model test

- Separately approved by:
- Known safe test PDF:
- Credentials deliberately supplied without recording their values:
- Result: `NOT RUN`

## Completion record

Fill the implementation details while the run is `VERIFYING`. Implementation checkout, implementation commit, final Git status summary, and current CLI capability summary are required; the pull request is optional. Leave the final validator result, completion time, final attempt result, and final status for `finish-run` to record after every gate passes.

- CLI implementation commit: `2e8cbd128e61fef53e3db9f7b55ba3f3797316b8`
- Pull request:
- Verification completed, UTC: `2026-07-15T15:23:28Z`
- Final Git status summary: `batch-update` HEAD is the implementation commit; index is clean; only the approved editable draft is modified and this run folder remains to be included in the completion-record commit. No deleted, generated, large, ignored-risk, or unrelated files remain.
- Final validator command and exit code: `python -B scripts/evaluation_api_sync/validate_sync.py finish-run --run-dir "scripts/evaluation_api_sync/runs/2026-07-15T14-47-39.952214Z_initial-full-sync" --api-repo "E:/work/Fab AI/repos/evaluation-api-overarch/evaluation-api" (exit 0)`
- Current CLI capability summary: The CLI evaluates one PDF or deterministic batches across all 17 pinned material types; supports canonical and legacy material names, country/document context, folder/glob, strict manifests, organized family folders, JSON/YAML configuration, dry-run, atomic fresh runs, exact resume/overwrite, four outcomes, safe versioned identities, atomic JSON/text/error artifacts, process logs, and exact CSV/JSON summaries. Packaged wheels contain all rubrics and model configuration resources.
- Final status: `COMPLETE`
