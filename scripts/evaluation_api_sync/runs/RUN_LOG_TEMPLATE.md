# Synchronization Run Log

This is the reusable template used by `start-run`; do not record a real run in this file. `start-run` generates and prepopulates a run-specific `RUN_LOG.md`. That generated log is the only mutable record inside a started run, while `PLAN.md` must remain unchanged.

## Run identity

- Run ID:
- Run folder:
- Plan path: `<run-folder>/PLAN.md`
- Plan SHA-256 file: `<run-folder>/PLAN.sha256`
- Plan SHA-256:
- Approved API target, full SHA:
- CLI base branch:
- CLI base, full SHA:
- Started, UTC:
- Status: `IMPLEMENTING`
- Implementation checkout:
- Replacement run, if superseded: `NONE`

Allowed statuses are `IMPLEMENTING`, `VERIFYING`, `STOPPED`, `COMPLETE`, and `SUPERSEDED`.

## Status history

Never erase a status change. Append one row for each transition.

| UTC timestamp | From | To | Reason or approval |
| --- | --- | --- | --- |
|  | `NOT STARTED` | `IMPLEMENTING` | Approved plan locked and real work started. |

## Attempts

A retry of the same locked plan stays in this folder. Append a row rather than creating or moving a run folder. Before `finish-run`, exactly one final row must remain `IN PROGRESS`; a successful finish closes it as `COMPLETE`.

| Attempt | Started, UTC | Ended, UTC | Result | Reason or next action |
| --- | --- | --- | --- | --- |
| `1` |  |  | `IN PROGRESS` |  |

## Command and decision log

Include the exact command, exit code, concise evidence, and next action. Use `PASS (exit 0)` for a successful mandatory row. Only `Docker checks` may be `NOT APPLICABLE`, with a reason. Do not delete mandatory rows or record secrets, credentials, full PDF content, or unnecessary command output.

| UTC timestamp | Phase | Command or decision | Result and exit code | Evidence or next action |
| --- | --- | --- | --- | --- |
|  | Start | Plan checksum verified |  |  |
|  | Start | Trusted remotes and pinned SHAs verified |  |  |
|  | Start | Full starting Git status recorded |  |  |
|  | Mirror | Managed-file dry-run |  |  |
|  | Mirror | Mirror applied |  |  |
|  | Verify | Exact mirror and inventory checks |  |  |
|  | Verify | Semantic checks |  |  |
|  | Verify | Direct upstream-core tests |  |  |
|  | Verify | CLI tests |  |  |
|  | Verify | Acceptance tests |  |  |
|  | Verify | Installed-wheel checks outside checkout |  |  |
|  | Verify | Docker checks |  |  |
|  | Finish | Full Git, generated-file, large-file, and secret review |  |  |
|  | Finish | Final validator |  |  |

## Managed-file results

`start-run` copies every managed row from `PLAN.md`. After completing and checking its planned action, set `Actual result` to `PASS` and record the destination and parity evidence without editing the plan.

| Planned path or scope | Planned action | Actual result | Evidence |
| --- | --- | --- | --- |
|  |  | `NOT RUN` |  |

## Requirement evidence

`start-run` adds one row for every `F-*` and `D-*` requirement in `PLAN.md`. Update each generated row with `PASS`, `FAIL`, `NOT RUN`, or `NOT APPLICABLE`; explain every `NOT APPLICABLE` result.

| Requirement | Result | Changed surfaces or preservation evidence | Command, test, or artifact evidence |
| --- | --- | --- | --- |
|  | `NOT RUN` |  |  |

## Acceptance-test evidence

`start-run` adds one row for every `T-*` test in `PLAN.md`. Update each generated row with its result and exact evidence.

| Test | Requirements | Result | Exact command and evidence |
| --- | --- | --- | --- |
|  |  | `NOT RUN` |  |

## Preserved CLI behaviour

`start-run` adds one row for every stable behaviour ID from `scripts/evaluation_api_sync/README.md`, except any explicit exception in `PLAN.md`. Update each generated row with its result and regression evidence.

| Preserved ID | Result | Test or evidence |
| --- | --- | --- |
|  | `NOT RUN` |  |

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

- CLI implementation commit:
- Pull request:
- Verification completed, UTC: `<RECORDED BY finish-run>`
- Final Git status summary:
- Final validator command and exit code: `<RECORDED BY finish-run>`
- Current CLI capability summary:
- Final status: `<RECORDED BY finish-run>`
