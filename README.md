# Evaluation Batch CLI
[![codecov](https://codecov.io/gh/AI-for-Education/evaluate-material-cli/graph/badge.svg?token=9VZADG2Z9S)](https://codecov.io/gh/AI-for-Education/evaluate-material-cli)

Standalone command-line tool to run legacy storybook, textbook, or lesson-plan PDF evaluations at scale.

## What It Does

- Evaluates one PDF or a full folder of PDFs.
- Supports multiple models in one batch run.
- Enforces explicit material choice via `--material-type`.
- Writes one JSON result file per `pdf x material type x model` combination.
- Skips already successful outputs by default (use `--overwrite` to force rerun).

## Installation

From the project root:

```bash
uv sync
```

Then run via:

```bash
uv run evaluate-material-cli --help
```

## API Keys

Set provider API keys in your shell environment before running the CLI.

Example (`zsh`/`bash`):

```bash
export GEMINI_API_KEY="your-gemini-key"
export OPENAI_API_KEY="your-openai-key"
export ANTHROPIC_API_KEY="your-anthropic-key"
```

You only need keys for the providers/models you actually use in a run.

From this repo's model config (`custom_models.yaml`), Google explicitly uses:

- `GEMINI_API_KEY`

OpenAI and Anthropic models use their standard env vars:

- `OPENAI_API_KEY`
- `ANTHROPIC_API_KEY`

## Rubrics

You must choose one rubric for each run:

- `storybook`
- `textbook`
- `lesson_plan`

These map to:

- `rubrics/storybook.yaml` plus `rubrics/storybook_common.yaml`
- `rubrics/textbook.yaml`
- `rubrics/lesson_plan.yaml`

These reproduce the three legacy material choices exposed by the Evaluation frontend. The
`--rubric-name` option and `rubric_name` config key remain accepted as compatibility aliases.

## Command Overview

### 1. Run a single PDF

```bash
uv run evaluate-material-cli run-one /path/to/book.pdf \
  --model gemini-3-flash \
  --material-type storybook \
  --output-dir outputs/storybooks
```

Common options:

- `--overwrite`: rerun even if successful output already exists
- `--verbose/--quiet`: toggle section progress logs
- `--document-context "..."`: prepend extra context to prompts

### 2. Run a batch folder

```bash
uv run evaluate-material-cli run-batch /path/to/pdfs \
  --model gemini-3-flash \
  --model gpt-5-mini-2025-08-07-medium \
  --material-type textbook \
  --output-dir outputs/textbooks
```

Notes:

- Pass `--model` multiple times for multi-model runs.
- Default file matcher is `*.pdf`; override with `--glob`.

Example with glob:

```bash
uv run evaluate-material-cli run-batch data/textbooks \
  --model gemini-3-flash \
  --material-type textbook \
  --glob "*.PDF"
```

### 3. Run from config file

```bash
uv run evaluate-material-cli run-from-config config.json
```

Supports JSON and YAML.

## Config Examples

### Batch mode

```json
{
  "mode": "batch",
  "input_dir": "data/textbooks",
  "models": ["gemini-3-flash", "gpt-5-mini-2025-08-07-medium"],
  "material_type": "textbook",
  "output_dir": "outputs/textbooks",
  "glob": "*.pdf",
  "overwrite": false,
  "verbose": true,
  "document_context": null
}
```

### Single mode

```json
{
  "mode": "one",
  "pdf_path": "data/storybooks/book_001.pdf",
  "model": "gemini-3-flash",
  "material_type": "storybook",
  "output_dir": "outputs/storybooks",
  "overwrite": false,
  "verbose": true,
  "document_context": null
}
```

## Output Files

Each run writes:

- `{pdf_stem}_{material_type}_{model}.json`

Example:

- `outputs/storybooks/my_book_storybook_gemini-3-flash.json`

Successful outputs include:

- raw section results
- material type (`rubric_name` is also retained as a compatibility alias)
- computed scores
- timestamp

Failure outputs include:

- error type
- error message
- timestamp

## Model Configuration

- Extra/custom model definitions: `custom_models.yaml`
- Optional model constraints (for example max pages): `supported_models.yaml`

If a model in `supported_models.yaml` has a `max_pages` value, the CLI validates PDF page count before evaluation.

## Quick Start

```bash
uv sync
uv run evaluate-material-cli run-batch data/storybooks \
  --model gemini-3-flash \
  --material-type storybook \
  --output-dir outputs/storybooks
```
