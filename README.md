# Evaluation Batch CLI
[![codecov](https://codecov.io/gh/AI-for-Education/evaluate-material-cli/graph/badge.svg?token=9VZADG2Z9S)](https://codecov.io/gh/AI-for-Education/evaluate-material-cli)

Standalone command-line tool to evaluate reading-book, textbook, and lesson-plan PDFs with Evaluation rubrics in line with the API ones.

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

Choose one of the 19 material types listed by `uv run evaluate-material-cli run-one --help`.

- **Reading books** — five rubrics for decodable, picture, and informational books
- **Textbooks** — four rubrics for literacy and numeracy
- **Lesson plans** — seven subject-specific rubrics
- **General-purpose rubrics** — `storybook`, `textbook`, and `lesson_plan`

`--rubric-name` and `rubric_name` remain aliases for `--material-type` and `material_type`.

### Country context

Country input is optional for all 19 rubrics. Set `--country-context` or `country_context` in config.

- **Reading books (5), textbooks (4), and lesson plans (7).** The JSON report stores the selected
  country as `country_context`. Of the five reading-book rubrics, the four picture and informational
  variants use it for Cultural Relevancy. The decodable rubric needs no country. Textbooks use it
  for Topical Relevancy, and lesson plans use it for Cultural Relevance and Representation plus two
  Use of Visual Aids checks. These checks are `N/A` when country is blank.
- **Legacy `storybook`, `textbook`, and `lesson_plan`.** The CLI checks the PDF. If it cannot
  identify the country, the gated section is `N/A`.

## Command Overview

### 1. Run a single PDF

```bash
uv run evaluate-material-cli run-one /path/to/lesson.pdf \
  --model gemini-3-flash \
  --material-type lesson_plan_numeracy \
  --country-context Kenya \
  --output-dir outputs/lessons
```

Common options:

- `--overwrite`: rerun even if successful output already exists
- `--verbose/--quiet`: toggle section progress logs
- `--document-context "..."`: prepend extra context to prompts

### 2. Run a batch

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

#### Provider batch API (lower cost)

Add `--batch` to `run-one` or `run-batch` (or `"batch": true` in a config file) to send requests
through the provider's batch API instead of live calls. Batch requests cost about half as much but
can take from minutes up to 24 hours. Prompts, retries and scoring are unchanged.

- Supported for Anthropic, OpenAI and Google GenAI models.
- In `run-batch`, all PDF/model pairs are evaluated at once so their requests share batches.
- Keep the process running until it finishes. If it is stopped, rerunning skips PDFs that already
  have a successful result.

### 3. Run from config file

```bash
uv run evaluate-material-cli run-from-config config.json
```

Supports JSON and YAML.
A batch run uses one optional country setting for all PDFs.

## Config Examples

### Batch mode

```json
{
  "mode": "batch",
  "input_dir": "data/textbooks",
  "models": ["gemini-3-flash", "gpt-5-mini-2025-08-07-medium"],
  "material_type": "textbook_literacy_independent_use",
  "country_context": "Kenya",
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

For non-legacy rubrics, changing the country used for scoring or the document context reruns the evaluation and replaces the saved JSON.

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
