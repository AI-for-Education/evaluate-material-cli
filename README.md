# Evaluate Material CLI

[![codecov](https://codecov.io/gh/AI-for-Education/evaluate-material-cli/graph/badge.svg?token=9VZADG2Z9S)](https://codecov.io/gh/AI-for-Education/evaluate-material-cli)

Offline-first command-line evaluation for educational PDFs. The CLI uses the Evaluation API rubric and scoring engine without copying API routes, authentication, storage, or deployment services.

## Install and inspect

```bash
uv sync
uv run evaluate-material-cli --help
uv run evaluate-material-cli list-material-types
```

Set only the provider credentials required by the selected model (`GEMINI_API_KEY`, `OPENAI_API_KEY`, or `ANTHROPIC_API_KEY`). Credentials are never written to result identities, metadata, summaries, or process logs.

The synchronized registry contains 17 material types:

- `storybook`, `storybook_decodable`, `storybook_picture_child`, `storybook_picture_adult`
- `textbook`, `textbook_numeracy_independent_use`, `textbook_numeracy_teacher_mediated`, `textbook_literacy_independent_use`, `textbook_literacy_teacher_mediated`
- `lesson_plan`, `lesson_plan_numeracy`, `lesson_plan_literacy_phonics`, `lesson_plan_literacy_vocabulary`, `lesson_plan_literacy_grammar`, `lesson_plan_literacy_writing`, `lesson_plan_literacy_reading_comprehension`, `lesson_plan_literacy_handwriting`

`--material-type` and `material_type` are canonical. The older `--rubric-name` and `rubric_name` names remain compatible aliases; conflicting values are rejected.

## Run one PDF

```bash
uv run evaluate-material-cli run-one lesson.pdf \
  --model gemini-3-flash \
  --material-type lesson_plan_numeracy \
  --country-context Kenya \
  --document-context "Teacher guide" \
  --output-dir outputs
```

The selected model is always explicit. A successful or incomplete evaluation atomically writes:

- `<item-id>_result.json`, containing raw sections, scores, material/model metadata, versioned identity, status, and timestamps;
- `<item-id>_score_report.txt`, also printed to standard output even with `--quiet`.

An exact complete success is skipped unless `--overwrite` is supplied. Incomplete and failed results are never cached as success. `run-one` exits non-zero for `incomplete` or `failed`.

Country context is trimmed and kept separate from document context. It reaches evaluator prompts and identity only for registry entries that consume selected-country context; the supplied value remains visible in result metadata.

## Run a folder batch

```bash
uv run evaluate-material-cli run-batch data/storybooks \
  --model gemini-3-flash \
  --model gpt-5-mini-2025-08-07-medium \
  --material-type storybook_picture_child \
  --country-context Kenya \
  --glob "*.pdf" \
  --output-dir outputs
```

A fresh batch reserves exactly one run folder named:

```text
api-<api-sha-prefix>_<UTC timestamp>[-N]/
```

It contains `run_metadata.json`, append-only `process_log.jsonl`, deterministic family/item directories, `batch_summary.json`, and `batch_summary.csv`. Item parsing, page checking, evaluation, scoring, and artifact failures are isolated so later items continue. The final command exits non-zero if any item is incomplete or failed.

Use `--dry-run` to perform structural validation, PDF hashing, identity construction, deterministic expansion, and resume classification without creating any file or directory or calling a model.

## CSV manifest mode

```bash
uv run evaluate-material-cli run-batch \
  --manifest-csv batch.csv \
  --dry-run \
  --output-dir outputs
```

Allowed columns are exactly:

```text
enabled,pdf_path,category,material_type,model,country_context,document_context,output_label
```

Missing or blank `enabled` means true; its only nonblank values are `true` and `false` (case-insensitive). Enabled rows require `pdf_path`, `material_type`, and `model`. Relative PDF paths resolve from the manifest directory. Disabled rows are reported but do not create items or summary rows. Manifest rows are authoritative, so folder, model, material, family-default, and context overrides are rejected.

## Organized folders

```text
materials/
├── lesson_plan/
├── storybook/
└── textbook/
```

```bash
uv run evaluate-material-cli run-batch materials \
  --organized-folders \
  --model gemini-3-flash \
  --family-default lesson_plan=lesson_plan_numeracy \
  --dry-run
```

Direct child folders must be registered families. PDFs are discovered recursively and ordered by family, relative path, then supplied model order. Each family uses its single registry default unless a valid `FAMILY=MATERIAL` override selects another material in that family.

## Resume one selected run

```bash
uv run evaluate-material-cli run-batch data/storybooks \
  --model gemini-3-flash \
  --material-type storybook \
  --resume-run outputs/api-04076d894a80_2026-07-15T12-00-00.000000Z
```

Resume never searches old folders and never creates a new one. The selected run must match the API SHA, nonblank CLI build identity, schema version, and ordered item-plan digest. Exact complete successes skip; missing artifacts, partial files, incomplete results, failed results, and identity mismatches rerun. Batch `--overwrite` is valid only with `--resume-run` and only affects that run.

## JSON/YAML configuration

Single mode:

```yaml
mode: one
pdf_path: lesson.pdf
model: gemini-3-flash
material_type: lesson_plan_numeracy
country_context: Kenya
document_context: Teacher guide
output_dir: outputs
overwrite: false
verbose: true
```

Batch mode accepts the command options as snake-case keys, including `input_dir`, `models`, `material_type`, `glob`, `manifest_csv`, `organized_folders`, `family_defaults`, `dry_run`, `resume_run`, `run_label`, `country_context`, and `document_context`.

```bash
uv run evaluate-material-cli run-from-config config.yaml
```

## Output identity and statuses

Item identity is canonical JSON hashed from PDF content, material type, model ID, redacted behavior-affecting model configuration, relevant normalized context hashes, the full Evaluation API target SHA, and schema version. Source paths, item order, run labels, and output labels do not affect identity.

Statuses are:

- `success`: scoring and every mandatory artifact completed; eligible for exact resume.
- `incomplete`: one or more evaluation sections failed; data and scores are retained, but resume retries it.
- `failed`: the item could not produce a valid result; resume retries it.
- `skipped`: the explicitly selected run already contains the exact complete success.

## Development checks

```bash
uv run pytest
uv run ruff check src tests
uv build --wheel
```

The wheel force-includes all rubrics plus `custom_models.yaml` and `supported_models.yaml`, so installed commands work outside the source checkout. Normal tests mock model calls and require no live credentials.
