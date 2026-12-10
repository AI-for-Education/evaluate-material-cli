"""Batch execution helpers for rubric-based PDF evaluations."""

from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path
from typing import Any

import yaml
from pypdf import PdfReader

from ._resources import RESOURCE_ROOT
from .base_scorer import MATERIAL_CONFIGS, evaluate_resource
from .criteria import LEGACY_MATERIAL_TYPES, SELECTED_COUNTRY_CONTEXT_TYPES, MaterialType
from .score_calculator import calculate_scores_from_results, scores_to_dict

SUPPORTED_MODELS_PATH = RESOURCE_ROOT / "supported_models.yaml"
# Evaluations in batch mode mostly wait on the provider, so many can run at once.
BATCH_MAX_CONCURRENT_EVALUATIONS = 256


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


def output_path_for(
    pdf_path: Path,
    model_name: str,
    material_type: MaterialType,
    output_dir: Path,
) -> Path:
    """Return a path unique to a PDF, material type, and model."""
    return output_dir / f"{pdf_path.stem}_{material_type}_{_safe_model_name(model_name)}.json"


def _result_context(
    material_type: MaterialType, country_context: str | None, document_context: str | None
) -> dict[str, str | None]:
    if material_type in LEGACY_MATERIAL_TYPES:
        return {}

    effective_country = None
    if country_context and material_type in SELECTED_COUNTRY_CONTEXT_TYPES:
        effective_country = country_context.strip() or None
    document_hash = sha256(document_context.encode("utf-8")).hexdigest() if document_context else None
    return {
        "country_context": effective_country,
        "document_context_hash": document_hash,
    }


def is_successful_result(path: Path, *, context: dict[str, str | None] | None = None) -> bool:
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (ValueError, OSError):
        return False

    if not isinstance(data, dict) or "error" in data or data.get("failed_sections"):
        return False
    sections = data.get("sections")
    if not isinstance(sections, dict) or not sections:
        return False
    for rows in sections.values():
        if not isinstance(rows, list) or not rows:
            return False
        for row in rows:
            if not isinstance(row, dict):
                return False
            justification = row.get("justification")
            if not isinstance(justification, str) or not justification.strip():
                return False
    if not context:
        return True

    scores = data.get("scores")
    return (
        isinstance(scores, dict)
        and "final_score" in scores
        and data.get("failed_sections") == []
        and all(key in data and data[key] == value for key, value in context.items())
    )


def evaluate_one(
    *,
    pdf_path: Path,
    model_name: str,
    material_type: MaterialType,
    output_dir: Path,
    verbose: bool,
    overwrite: bool,
    document_context: str | None = None,
    country_context: str | None = None,
    batch: bool = False,
) -> EvaluationOutcome:
    output_dir.mkdir(parents=True, exist_ok=True)
    out_path = output_path_for(pdf_path, model_name, material_type, output_dir)
    context = _result_context(material_type, country_context, document_context)

    if not overwrite and is_successful_result(out_path, context=context):
        return EvaluationOutcome(
            success=True,
            output_path=out_path,
            payload={"status": "skipped", "reason": "existing_successful_result"},
        )

    try:
        _validate_pdf_pages_for_model(pdf_path, model_name)

        config = MATERIAL_CONFIGS[material_type]
        result = evaluate_resource(
            pdf_path=pdf_path,
            model_name=model_name,
            verbose=verbose,
            document_context=document_context,
            country_context=context.get("country_context"),
            batch=batch,
            **config,
        )
        criteria_defs = config["criteria_loader"]()
        question_map = {
            criterion.id: criterion.question
            for section in criteria_defs.values()
            for criterion in section.criteria
        }
        for section_results in result.get("sections", {}).values():
            for criterion_result in section_results:
                criterion_result["question"] = question_map.get(
                    criterion_result.get("criterion_id", ""),
                    "",
                )

        score_data = scores_to_dict(calculate_scores_from_results(result, material_type))
        payload = {
            **result,
            **context,
            "material_type": material_type,
            # Kept as an output alias for consumers of earlier CLI results.
            "rubric_name": material_type,
            "scores": score_data,
            "evaluated_at": datetime.now(UTC).isoformat(),
        }
        success = True
    except Exception as exc:
        payload = {
            **context,
            "pdf_path": str(pdf_path),
            "model": model_name,
            "material_type": material_type,
            "rubric_name": material_type,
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
    material_type: MaterialType,
    output_dir: Path,
    glob_pattern: str,
    verbose: bool,
    overwrite: bool,
    document_context: str | None = None,
    country_context: str | None = None,
    batch: bool = False,
) -> dict[str, dict[str, int]]:
    pdf_paths = sorted(input_dir.glob(glob_pattern))
    if not pdf_paths:
        raise FileNotFoundError(f"No files matched '{glob_pattern}' in {input_dir}")

    stats = {model: {"success": 0, "failed": 0, "skipped": 0} for model in models}

    total = len(pdf_paths) * len(models)
    completed = 0

    def run_pair(pdf_path: Path, model_name: str) -> EvaluationOutcome:
        try:
            return evaluate_one(
                pdf_path=pdf_path,
                model_name=model_name,
                material_type=material_type,
                output_dir=output_dir,
                verbose=verbose,
                overwrite=overwrite,
                document_context=document_context,
                country_context=country_context,
                batch=batch,
            )
        except Exception as exc:  # pragma: no cover - defensive guard against future regressions
            out_path = output_path_for(pdf_path, model_name, material_type, output_dir)
            output_dir.mkdir(parents=True, exist_ok=True)
            payload = {
                **_result_context(material_type, country_context, document_context),
                "pdf_path": str(pdf_path),
                "model": model_name,
                "material_type": material_type,
                "rubric_name": material_type,
                "error": str(exc),
                "error_type": type(exc).__name__,
                "evaluated_at": datetime.now(UTC).isoformat(),
            }
            with open(out_path, "w", encoding="utf-8") as f:
                json.dump(payload, f, indent=2)
            return EvaluationOutcome(success=False, output_path=out_path, payload=payload)

    def record(pdf_path: Path, model_name: str, outcome: EvaluationOutcome) -> None:
        nonlocal completed
        completed += 1
        progress = f"[{completed}/{total}]"
        label = f"{pdf_path.name} / {model_name}" if batch else model_name
        if outcome.payload.get("status") == "skipped":
            print(f"  {progress} {label}: SKIPPED")
            stats[model_name]["skipped"] += 1
        elif outcome.success:
            print(f"  {progress} {label}: SUCCESS")
            stats[model_name]["success"] += 1
        else:
            print(f"  {progress} {label}: FAILED ({outcome.payload.get('error_type')})")
            stats[model_name]["failed"] += 1

    if batch:
        # Run every PDF/model pair at once so their requests share provider batches.
        pairs = [(pdf_path, model_name) for pdf_path in pdf_paths for model_name in models]
        print(f"\nBatch mode: submitting {len(pairs)} evaluations; this can take minutes to hours.")
        with ThreadPoolExecutor(max_workers=min(len(pairs), BATCH_MAX_CONCURRENT_EVALUATIONS)) as pool:
            futures = {pool.submit(run_pair, *pair): pair for pair in pairs}
            for future in as_completed(futures):
                record(*futures[future], future.result())
        return stats

    for pdf_path in pdf_paths:
        print(f"\nPDF: {pdf_path.name}")
        for model_name in models:
            record(pdf_path, model_name, run_pair(pdf_path, model_name))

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
