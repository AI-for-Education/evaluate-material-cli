# Batch Features Draft Template

This file is the reusable blank structure for future proposals. Do not record the current proposal here; put current planning information in `BATCH_FEATURES_DRAFT.md`.

Use `scripts/evaluation_api_sync/README.md` as the authoritative process, scope, preservation, and safety guide.

## How to use this draft

1. Use `BATCH_FEATURES_DRAFT.md` as the stable default working file. Reset it from this template only after any previous started run has safely preserved its locked `PLAN.md`.
2. Fetch the trusted API `origin/main`, select the approved local CLI base branch, and record both exact commits.
3. Resolve every placeholder, `REVIEW`, and pending human decision.
4. Leave all acceptance-evidence cells blank; execution evidence belongs in a future run's `RUN_LOG.md`.
5. Repeatedly run `review` and `validate-draft`; neither command creates a lock or run.
6. Leave both approval fields blank until real implementation is ready to begin.
7. Once a human approves, run `start-run`. It copies `BATCH_FEATURES_DRAFT.md` to `runs/<timestamp>_<run-id>/PLAN.md`, writes `PLAN.sha256`, and generates a prepopulated `RUN_LOG.md`.
8. Never edit the run's `PLAN.md`. Record all progress and evidence in its `RUN_LOG.md`.

Repository paths are written from the repository root.

## Run identity

- Run ID: `<SAFE RUN ID>`
- Sync mode: `<INITIAL_FULL_SYNC or INCREMENTAL>`
- Draft started: `<YYYY-MM-DD>`
- Previous completed run: `<NONE for INITIAL_FULL_SYNC or repository-root run path>`
- Previous completed API target: `<UNKNOWN for INITIAL_FULL_SYNC or FULL-SHA>`
- Candidate API `origin/main`, full SHA: `<FULL-SHA>`
- Approved API target, full SHA: `<FULL-SHA>`
- CLI base branch: `<LOCAL BRANCH NAME>`
- CLI base, full SHA: `<FULL-SHA>`
- One-run discovery sources, behaviour only: `<NONE or exact source and full commit SHA>`

Approved for execution by:

Approved at, UTC:

## 1. Managed-file review

During drafting, use `REVIEW` for an unresolved comparison. For `validate-draft` to pass, replace every `REVIEW` with `MATCHES`, `ADD`, `REPLACE`, `DELETE`, or `MIXED`. Use `MIXED` only for a grouped scope with more than one add, replace, or delete action; list every action and path in the evidence cell.

| Path or scope | Result | Required action or evidence |
| --- | --- | --- |
| `rubrics/` | `<RESULT>` | `<ACTION>` |
| `src/llm_evaluations/base_scorer.py` | `<RESULT>` | `<ACTION>` |
| `src/llm_evaluations/criteria.py` | `<RESULT>` | `<ACTION>` |
| `src/llm_evaluations/score_calculator.py` | `<RESULT>` | `<ACTION>` |
| `custom_models.yaml` | `<RESULT>` | `<ACTION>` |
| `supported_models.yaml` | `<RESULT>` | `<ACTION>` |
| applicable upstream core tests and fixtures | `<RESULT>` | `<ACTION>` |
| `cmd.py`, `runner.py`, packaging, CLI tests, and README | `<RESULT>` | `<ACTION>` |

### Approved implementation paths

List the maximum repository-root file scope this proposal may change. A trailing `/` approves that directory tree; every other entry approves one exact file. Do not use globs. The locked plan may narrow, but never expand, the validator's fixed safety ceiling.

| Repository-root path or prefix | Approval basis |
| --- | --- |
| `src/evaluate_material_cli/cmd.py` | `<REQUIREMENT OR MIRROR BASIS>` |

## 2. Requirements

During drafting, `DISCOVERED - PENDING HUMAN APPROVAL` marks an unresolved decision. For `validate-draft` to pass, replace it with `TO ADD`, `ALREADY SUPPORTED`, `DEFERRED`, or `OUT OF SCOPE`.

| ID | Disposition | Exact behaviour and affected surfaces | Source evidence |
| --- | --- | --- | --- |
| `F-001` | `<DISPOSITION>` | `<COMMANDS, FLAGS, CONFIG KEYS, OUTPUTS, STATUSES, AND EXIT BEHAVIOUR>` | `<SOURCE>` |

## 3. Preserved-behaviour exceptions

Default: **None.**

Keep every stable behaviour in `scripts/evaluation_api_sync/README.md`. Add a row only when this plan explicitly changes or removes one.

| Preserved ID | Approved change or removal | Replacement and acceptance-test ID |
| --- | --- | --- |
| `NONE` | No preserved behaviour is approved for deletion. | All preserved IDs require regression evidence. |

## 4. Output, identity, resume, and outcome contract

- Output folder rule: `<EXACT RULE>`
- Output schema version: `<VERSION>`
- Item identity fields and normalization: `<EXACT FIELDS>`
- Resume selection and matching: `<EXACT RULE>`
- `success`: `<DEFINITION AND EXIT BEHAVIOUR>`
- `incomplete`: `<DEFINITION, SAVED DATA, RETRY, SCORE, AND EXIT BEHAVIOUR>`
- `failed`: `<DEFINITION, SAVED DATA, RETRY, AND EXIT BEHAVIOUR>`
- `skipped`: `<DEFINITION AND EXIT BEHAVIOUR>`

## 5. Acceptance tests

| ID | Requirement | Exact assertion |
| --- | --- | --- |
| `T-001` | `F-001` | `<INPUT, ACTION, OUTPUT, STATUS, AND EXIT CODE>` |

## 6. Final evidence required in the run log

The future `RUN_LOG.md` must record:

- evidence for every requirement and acceptance test;
- managed-file and semantic-check results;
- direct core, CLI, installed-wheel, and Docker test commands and exit codes;
- final Git, generated-file, large-file, and secret review;
- implementation commit and pull request, if any; and
- final capability summary.
