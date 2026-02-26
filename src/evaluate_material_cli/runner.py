"""Batch execution helpers for rubric-based PDF evaluations."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

import yaml
from pypdf import PdfReader

from .base_scorer import MATERIAL_CONFIGS, evaluate_resource
from .score_calculator import calculate_scores_from_results, scores_to_dict

RubricName = Literal["storybook", "textbook"]

SUPPORTED_MODELS_PATH = Path(__file__).parent.parent.parent / "supported_models.yaml"


@dataclass
class EvaluationOutcome:
    """Serializable result for one evaluated model/PDF pair."""

    success: bool
    output_path: Path
    payload: dict[str, Any]


def _load_supported_models() -> dict[str, dict[str, Any]]:
    if not SUPPORTED_MODELS_PATH.exists():
        return {}
    with open(SUPPORTED_MODELS_PATH, encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}
    if not isinstance(data, dict):
        return {}
    return data


def _validate_pdf_pages_for_model(pdf_path: Path, model_name: str) -> None:
    models = _load_supported_models()
    model_data = models.get(model_name)
    if not model_data:
        return

    max_pages = model_data.get("max_pages")
    if not isinstance(max_pages, int):
        return

    try:
        page_count = len(PdfReader(pdf_path).pages)
    except Exception as exc:  # pragma: no cover - passthrough for malformed PDFs
        raise ValueError(f"Could not read PDF at {pdf_path}: {exc}") from exc

    if page_count > max_pages:
        display_name = model_data.get("display_name", model_name)
        raise ValueError(f"PDF has {page_count} pages but {display_name} supports at most {max_pages} pages.")


def _safe_model_name(model_name: str) -> str:
    return model_name.replace("/", "_")


def output_path_for(pdf_path: Path, model_name: str, output_dir: Path) -> Path:
    return output_dir / f"{pdf_path.stem}_{_safe_model_name(model_name)}.json"


def is_successful_result(path: Path) -> bool:
    if not path.exists():
        return False

    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (json.JSONDecodeError, OSError):
        return False

    return "error" not in data and "sections" in data


def evaluate_one(
    *,
    pdf_path: Path,
    model_name: str,
    rubric_name: RubricName,
    output_dir: Path,
    verbose: bool,
    overwrite: bool,
    document_context: str | None = None,
) -> EvaluationOutcome:
    output_dir.mkdir(parents=True, exist_ok=True)
    out_path = output_path_for(pdf_path, model_name, output_dir)

    if not overwrite and is_successful_result(out_path):
        return EvaluationOutcome(
            success=True,
            output_path=out_path,
            payload={"status": "skipped", "reason": "existing_successful_result"},
        )

    _validate_pdf_pages_for_model(pdf_path, model_name)

    config = MATERIAL_CONFIGS[rubric_name]

    try:
        result = evaluate_resource(
            pdf_path=pdf_path,
            model_name=model_name,
            verbose=verbose,
            document_context=document_context,
            **config,
        )
        score_data = scores_to_dict(calculate_scores_from_results(result, rubric_name))
        payload = {
            **result,
            "rubric_name": rubric_name,
            "scores": score_data,
            "evaluated_at": datetime.now(UTC).isoformat(),
        }
        success = True
    except Exception as exc:
        payload = {
            "pdf_path": str(pdf_path),
            "model": model_name,
            "rubric_name": rubric_name,
            "error": str(exc),
            "error_type": type(exc).__name__,
            "evaluated_at": datetime.now(UTC).isoformat(),
        }
        success = False

    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2)

    return EvaluationOutcome(success=success, output_path=out_path, payload=payload)


def evaluate_batch(
    *,
    input_dir: Path,
    models: list[str],
    rubric_name: RubricName,
    output_dir: Path,
    glob_pattern: str,
    verbose: bool,
    overwrite: bool,
    document_context: str | None = None,
) -> dict[str, dict[str, int]]:
    pdf_paths = sorted(input_dir.glob(glob_pattern))
    if not pdf_paths:
        raise FileNotFoundError(f"No files matched '{glob_pattern}' in {input_dir}")

    stats = {model: {"success": 0, "failed": 0, "skipped": 0} for model in models}

    total = len(pdf_paths) * len(models)
    completed = 0

    for pdf_path in pdf_paths:
        print(f"\nPDF: {pdf_path.name}")

        for model_name in models:
            completed += 1
            progress = f"[{completed}/{total}]"
            outcome = evaluate_one(
                pdf_path=pdf_path,
                model_name=model_name,
                rubric_name=rubric_name,
                output_dir=output_dir,
                verbose=verbose,
                overwrite=overwrite,
                document_context=document_context,
            )

            if outcome.payload.get("status") == "skipped":
                print(f"  {progress} {model_name}: SKIPPED")
                stats[model_name]["skipped"] += 1
            elif outcome.success:
                print(f"  {progress} {model_name}: SUCCESS")
                stats[model_name]["success"] += 1
            else:
                print(f"  {progress} {model_name}: FAILED ({outcome.payload.get('error_type')})")
                stats[model_name]["failed"] += 1

    return stats


def load_config(path: Path) -> dict[str, Any]:
    with open(path, encoding="utf-8") as f:
        if path.suffix.lower() in {".yaml", ".yml"}:
            data = yaml.safe_load(f)
        else:
            data = json.load(f)

    if not isinstance(data, dict):
        raise ValueError("Configuration must be a JSON/YAML object")

    return data
