"""Local single and batch execution for material evaluations."""

from __future__ import annotations

import csv
import hashlib
import json
import os
import re
import tempfile
from dataclasses import dataclass, field
from datetime import UTC, datetime
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from typing import Any, Literal

import yaml
from pypdf import PdfReader

from . import criteria as _criteria_module
from .base_scorer import MATERIAL_CONFIGS, SELECTED_COUNTRY_CONTEXT_TYPES, evaluate_resource
from .score_calculator import (
    CRITERIA_LOADERS,
    calculate_scores_from_results,
    format_scores_report,
    scores_to_dict,
)

API_TARGET_SHA = "04076d894a80b3854cf16b402e515b5cc8a1203b"
SCHEMA_VERSION = 1
_MODULE_PATH = Path(__file__).resolve()
PACKAGE_ROOT = next(
    (root for root in (_MODULE_PATH.parents[2], _MODULE_PATH.parents[1]) if (root / "rubrics").is_dir()),
    _MODULE_PATH.parents[2],
)
_criteria_module._RUBRICS_DIR = PACKAGE_ROOT / "rubrics"
SUPPORTED_MODELS_PATH = PACKAGE_ROOT / "supported_models.yaml"
CUSTOM_MODELS_PATH = PACKAGE_ROOT / "custom_models.yaml"
SUMMARY_FIELDS = (
    "run_id",
    "order",
    "item_id",
    "status",
    "source",
    "output_label",
    "pdf_path",
    "pdf_sha256",
    "material_family",
    "material_type",
    "model",
    "model_config_sha256",
    "country_context",
    "country_context_hash",
    "document_context_hash",
    "failed_sections",
    "api_target_sha",
    "cli_build_identity",
    "schema_version",
    "started_at_utc",
    "finished_at_utc",
    "result_path",
    "report_path",
    "error_path",
    "error_stage",
    "error_type",
    "error_message",
)
MANIFEST_COLUMNS = {
    "enabled",
    "pdf_path",
    "category",
    "material_type",
    "model",
    "country_context",
    "document_context",
    "output_label",
}
SAFE_COMPONENT_RE = re.compile(r"^[A-Za-z0-9._-]+$")
WINDOWS_DEVICE_NAMES = {
    "CON",
    "PRN",
    "AUX",
    "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}
OutcomeStatus = Literal["success", "incomplete", "failed", "skipped"]


@dataclass(frozen=True)
class MaterialSpec:
    """One source of truth for evaluator, criteria, score, family, and context routing."""

    evaluator_config: dict[str, Any]
    criteria_loader: Any
    scoring_loader: Any
    family: str
    family_default: bool
    consumes_country_context: bool


def _family_for(material: str) -> str:
    if material.startswith("lesson_plan"):
        return "lesson_plan"
    if material.startswith("storybook"):
        return "storybook"
    if material.startswith("textbook"):
        return "textbook"
    raise ValueError(f"Material has no registered family: {material}")


MATERIAL_REGISTRY: dict[str, MaterialSpec] = {
    material: MaterialSpec(
        evaluator_config=config,
        criteria_loader=config["criteria_loader"],
        scoring_loader=CRITERIA_LOADERS[material],
        family=_family_for(material),
        family_default=material in {"storybook", "textbook", "lesson_plan"},
        consumes_country_context=material in SELECTED_COUNTRY_CONTEXT_TYPES,
    )
    for material, config in MATERIAL_CONFIGS.items()
}


def validate_material_registry() -> None:
    """Reject upstream registry drift or unsafe/ambiguous family metadata."""

    if set(MATERIAL_CONFIGS) != set(CRITERIA_LOADERS) or set(MATERIAL_CONFIGS) != set(MATERIAL_REGISTRY):
        raise RuntimeError("Evaluator, criteria, and scoring material registries differ")
    families: dict[str, list[str]] = {}
    seen_casefold: set[str] = set()
    for material, spec in MATERIAL_REGISTRY.items():
        _validate_component(spec.family, "material family")
        folded = material.casefold()
        if folded in seen_casefold:
            raise RuntimeError(f"Duplicate material key ignoring case: {material}")
        seen_casefold.add(folded)
        families.setdefault(spec.family, []).append(material)
    for family, materials in families.items():
        defaults = [name for name in materials if MATERIAL_REGISTRY[name].family_default]
        if len(defaults) != 1:
            raise RuntimeError(f"Family {family!r} must have exactly one default; found {defaults}")


@dataclass
class EvaluationOutcome:
    """Serializable result for one evaluated model/PDF pair."""

    success: bool
    output_path: Path
    payload: dict[str, Any]
    report_path: Path | None = None


@dataclass
class BatchItem:
    order: int
    pdf_path: Path
    material_type: str
    model: str
    source: str
    country_context: str | None = None
    document_context: str | None = None
    output_label: str | None = None
    family: str = ""
    pdf_sha256: str = ""
    model_config_sha256: str = ""
    country_context_hash: str | None = None
    document_context_hash: str | None = None
    identity: dict[str, Any] = field(default_factory=dict)
    identity_digest: str = ""
    item_id: str = ""
    digest_prefix: str = ""
    action: Literal["run", "rerun", "skip"] = "run"


class BatchExecutionResult(dict[str, dict[str, int]]):
    """Backwards-compatible per-model counts plus run-level outcome details."""

    def __init__(
        self,
        counts: dict[str, dict[str, int]],
        *,
        run_root: Path | None,
        rows: list[dict[str, Any]],
        exit_code: int,
    ) -> None:
        super().__init__(counts)
        self.run_root = run_root
        self.rows = rows
        self.exit_code = exit_code


def _utc_now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def _cli_build_identity() -> str:
    try:
        return f"evaluate-material-cli/{version('evaluate-material-cli')}"
    except PackageNotFoundError:
        return "evaluate-material-cli/0.1.0"


def _canonical_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _sha256_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def _sha256_text(value: str) -> str:
    return _sha256_bytes(value.encode("utf-8"))


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _normalize_context(value: str | None) -> str | None:
    if value is None:
        return None
    value = value.strip()
    return value or None


def _validate_label(value: str | None, label: str) -> str | None:
    value = _normalize_context(value)
    if value is None:
        return None
    if len(value) > 120:
        raise ValueError(f"{label} must be at most 120 Unicode characters")
    if any(ord(char) < 32 or ord(char) == 127 for char in value):
        raise ValueError(f"{label} may not contain control characters")
    return value


def _validate_component(value: str, label: str) -> None:
    if (
        not value
        or len(value) > 64
        or not SAFE_COMPONENT_RE.fullmatch(value)
        or value in {".", ".."}
        or value[-1] in {".", " "}
        or value.split(".", 1)[0].upper() in WINDOWS_DEVICE_NAMES
    ):
        raise ValueError(f"Unsafe {label}: {value!r}")


validate_material_registry()


def _load_yaml_mapping(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    with path.open(encoding="utf-8") as handle:
        value = yaml.safe_load(handle) or {}
    return value if isinstance(value, dict) else {}


def _load_supported_models() -> dict[str, dict[str, Any]]:
    return _load_yaml_mapping(SUPPORTED_MODELS_PATH)


def _redact_secrets(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            str(key): _redact_secrets(item)
            for key, item in value.items()
            if not re.search(r"(?:secret|credential|api[_-]?key|token|password)", str(key), re.I)
        }
    if isinstance(value, list):
        return [_redact_secrets(item) for item in value]
    return value


def _resolved_model_configuration(model: str) -> dict[str, Any]:
    supported = _load_supported_models()
    if model not in supported:
        raise ValueError(f"Unsupported model: {model}")
    custom = _load_yaml_mapping(CUSTOM_MODELS_PATH)
    selected: dict[str, Any] | None = None
    for provider, config in custom.items():
        if not isinstance(config, dict):
            continue
        models = config.get("models")
        if isinstance(models, dict) and model in models:
            selected = {
                "provider": provider,
                "provider_config": {key: item for key, item in config.items() if key != "models"},
                "model_config": models[model],
                "supported": supported[model],
            }
            break
    if selected is None:
        raise ValueError(f"Model {model!r} has no custom model configuration")
    return _redact_secrets(selected)


def _model_config_hash(model: str) -> str:
    return _sha256_text(_canonical_json(_resolved_model_configuration(model)))


def _validate_pdf_pages_for_model(pdf_path: Path, model_name: str) -> None:
    model_data = _load_supported_models().get(model_name)
    if not model_data:
        raise ValueError(f"Unsupported model: {model_name}")
    max_pages = model_data.get("max_pages")
    if not isinstance(max_pages, int):
        return
    try:
        page_count = len(PdfReader(pdf_path).pages)
    except Exception as exc:
        raise ValueError(f"Could not read PDF at {pdf_path}: {exc}") from exc
    if page_count > max_pages:
        display_name = model_data.get("display_name", model_name)
        raise ValueError(f"PDF has {page_count} pages but {display_name} supports at most {max_pages} pages.")


def resolve_material_type(material_type: str | None, rubric_name: str | None) -> str:
    canonical = _normalize_context(material_type)
    legacy = _normalize_context(rubric_name)
    if canonical and legacy and canonical != legacy:
        raise ValueError("Conflicting material_type and rubric_name values")
    value = canonical or legacy
    if not value:
        raise ValueError("A material type is required")
    if value not in MATERIAL_REGISTRY:
        raise ValueError(f"Unknown material type: {value}")
    return value


def _identity_for(
    *,
    pdf_sha256: str,
    material_type: str,
    model: str,
    model_config_sha256: str,
    country_context: str | None,
    document_context: str | None,
) -> dict[str, Any]:
    spec = MATERIAL_REGISTRY[material_type]
    relevant_country = country_context if spec.consumes_country_context else None
    return {
        "pdf_sha256": pdf_sha256,
        "material_type": material_type,
        "model": model,
        "model_config_sha256": model_config_sha256,
        "country_context_hash": _sha256_text(relevant_country) if relevant_country else None,
        "document_context_hash": _sha256_text(document_context) if document_context else None,
        "api_target_sha": API_TARGET_SHA,
        "schema_version": SCHEMA_VERSION,
    }


def _safe_stem(value: str) -> str:
    safe = re.sub(r"[^A-Za-z0-9._-]+", "-", value).strip(".-")
    return (safe or "item")[:48]


def _atomic_bytes(path: Path, payload: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    temporary = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    except Exception:
        temporary.unlink(missing_ok=True)
        raise


def _atomic_json(path: Path, payload: Any) -> None:
    _atomic_bytes(path, (json.dumps(payload, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))


def _atomic_text(path: Path, payload: str) -> None:
    _atomic_bytes(path, payload.encode("utf-8"))


def _relative_to(root: Path, path: Path | None) -> str | None:
    return path.relative_to(root).as_posix() if path is not None else None


def _complete_result(path: Path, identity: dict[str, Any], report_path: Path) -> bool:
    if not path.is_file() or not report_path.is_file():
        return False
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return False
    return data.get("status") == "success" and data.get("identity") == identity and bool(data.get("sections"))


def is_successful_result(path: Path) -> bool:
    """Compatibility helper for legacy callers."""

    if not path.exists():
        return False
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return False
    return data.get("status", "success") == "success" and "error" not in data and "sections" in data


def output_path_for(pdf_path: Path, model_name: str, output_dir: Path) -> Path:
    """Return the legacy filename for callers that still inspect this helper."""

    return output_dir / f"{pdf_path.stem}_{model_name.replace('/', '_')}.json"


def _score_report(
    *,
    item_id: str,
    material_type: str,
    model: str,
    status: str,
    failed_sections: list[str],
    scores: Any,
) -> str:
    failed = ", ".join(failed_sections) if failed_sections else "None"
    return (
        f"ITEM ID: {item_id}\n"
        f"MATERIAL: {material_type}\n"
        f"MODEL: {model}\n"
        f"STATUS: {status}\n"
        f"FAILED SECTIONS: {failed}\n\n"
        f"{format_scores_report(scores)}"
    )


def evaluate_one(
    *,
    pdf_path: Path,
    model_name: str,
    output_dir: Path,
    verbose: bool,
    overwrite: bool,
    material_type: str | None = None,
    rubric_name: str | None = None,
    document_context: str | None = None,
    country_context: str | None = None,
    output_label: str | None = None,
) -> EvaluationOutcome:
    """Evaluate one PDF with identity-aware skip, atomic JSON, and a text report."""

    material = resolve_material_type(material_type, rubric_name)
    document_context = _normalize_context(document_context)
    country_context = _normalize_context(country_context)
    output_label = _validate_label(output_label, "output label")
    pdf_path = pdf_path.resolve()
    if not pdf_path.is_file():
        raise FileNotFoundError(f"PDF not found: {pdf_path}")
    identity = _identity_for(
        pdf_sha256=_sha256_file(pdf_path),
        material_type=material,
        model=model_name,
        model_config_sha256=_model_config_hash(model_name),
        country_context=country_context,
        document_context=document_context,
    )
    digest = _sha256_text(_canonical_json(identity))
    item_id = f"{_safe_stem(pdf_path.stem)}-{digest[:16]}"
    result_path = output_dir / f"{item_id}_result.json"
    report_path = output_dir / f"{item_id}_score_report.txt"
    if not overwrite and _complete_result(result_path, identity, report_path):
        return EvaluationOutcome(
            True,
            result_path,
            {"status": "skipped", "reason": "existing_successful_result", "identity": identity},
            report_path,
        )

    started = _utc_now()
    spec = MATERIAL_REGISTRY[material]
    try:
        _validate_pdf_pages_for_model(pdf_path, model_name)
        result = evaluate_resource(
            pdf_path=pdf_path,
            model_name=model_name,
            verbose=verbose,
            document_context=document_context,
            country_context=country_context if spec.consumes_country_context else None,
            **spec.evaluator_config,
        )
        failed_sections = sorted(result.get("failed_sections") or [])
        status: OutcomeStatus = "incomplete" if failed_sections else "success"
        scores = calculate_scores_from_results(result, material)
        finished = _utc_now()
        payload = {
            **result,
            "status": status,
            "identity": identity,
            "item_id": item_id,
            "output_label": output_label,
            "material_type": material,
            "material_family": spec.family,
            "model_config_sha256": identity["model_config_sha256"],
            "supplied_country_context": country_context,
            "document_context_hash": identity["document_context_hash"],
            "scores": scores_to_dict(scores),
            "started_at_utc": started,
            "finished_at_utc": finished,
            "schema_version": SCHEMA_VERSION,
        }
        report = _score_report(
            item_id=item_id,
            material_type=material,
            model=model_name,
            status=status,
            failed_sections=failed_sections,
            scores=scores,
        )
        _atomic_json(result_path, payload)
        _atomic_text(report_path, report)
        return EvaluationOutcome(status == "success", result_path, payload, report_path)
    except Exception as exc:
        payload = {
            "status": "failed",
            "identity": identity,
            "item_id": item_id,
            "pdf_path": str(pdf_path),
            "model": model_name,
            "material_type": material,
            "error": str(exc),
            "error_type": type(exc).__name__,
            "started_at_utc": started,
            "finished_at_utc": _utc_now(),
            "schema_version": SCHEMA_VERSION,
        }
        _atomic_json(result_path, payload)
        return EvaluationOutcome(False, result_path, payload)


def _family_defaults(overrides: dict[str, str] | None) -> dict[str, str]:
    defaults = {spec.family: material for material, spec in MATERIAL_REGISTRY.items() if spec.family_default}
    for family, material in (overrides or {}).items():
        _validate_component(family, "family override")
        if material not in MATERIAL_REGISTRY or MATERIAL_REGISTRY[material].family != family:
            raise ValueError(f"Invalid family default {family}={material}")
        defaults[family] = material
    return defaults


def _parse_manifest(path: Path) -> tuple[list[dict[str, Any]], list[int]]:
    rows: list[dict[str, Any]] = []
    disabled: list[int] = []
    with path.open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.reader(handle)
        try:
            headers = next(reader)
        except StopIteration as exc:
            raise ValueError("Manifest is empty") from exc
        headers = [header.strip() for header in headers]
        if len(headers) != len(set(headers)):
            raise ValueError("Manifest contains duplicate headers")
        unknown = set(headers) - MANIFEST_COLUMNS
        if unknown:
            raise ValueError(f"Unknown manifest headers: {sorted(unknown)}")
        for row_number, values in enumerate(reader, start=2):
            if len(values) != len(headers):
                raise ValueError(f"Manifest row {row_number} has the wrong number of columns")
            row = dict(zip(headers, values, strict=True))
            enabled = row.get("enabled", "").strip().lower()
            if enabled not in {"", "true", "false"}:
                raise ValueError(f"Manifest row {row_number} has invalid enabled value")
            if enabled == "false":
                disabled.append(row_number)
                continue
            for required in ("pdf_path", "material_type", "model"):
                if not row.get(required, "").strip():
                    raise ValueError(f"Manifest row {row_number} requires {required}")
            row["row_number"] = row_number
            rows.append(row)
    return rows, disabled


def _assign_identities(items: list[BatchItem]) -> None:
    seen: set[str] = set()
    for item in items:
        item.pdf_path = item.pdf_path.resolve()
        if not item.pdf_path.is_file():
            raise FileNotFoundError(f"PDF not found: {item.pdf_path}")
        item.family = MATERIAL_REGISTRY[item.material_type].family
        item.pdf_sha256 = _sha256_file(item.pdf_path)
        item.model_config_sha256 = _model_config_hash(item.model)
        item.identity = _identity_for(
            pdf_sha256=item.pdf_sha256,
            material_type=item.material_type,
            model=item.model,
            model_config_sha256=item.model_config_sha256,
            country_context=item.country_context,
            document_context=item.document_context,
        )
        item.country_context_hash = item.identity["country_context_hash"]
        item.document_context_hash = item.identity["document_context_hash"]
        item.identity_digest = _sha256_text(_canonical_json(item.identity))
        if item.identity_digest in seen:
            raise ValueError(f"Duplicate resolved item identity for {item.pdf_path}")
        seen.add(item.identity_digest)

    used: set[str] = set()
    for item in items:
        width = 16
        while item.identity_digest[:width].casefold() in used:
            width += 2
            if width > len(item.identity_digest):
                raise ValueError("Could not allocate a unique identity prefix")
        item.digest_prefix = item.identity_digest[:width]
        used.add(item.digest_prefix.casefold())
        item.item_id = f"{_safe_stem(item.pdf_path.stem)}-{item.digest_prefix}"


def _plan_items(
    *,
    input_dir: Path | None,
    models: list[str] | None,
    material_type: str | None,
    rubric_name: str | None,
    glob_pattern: str,
    manifest_csv: Path | None,
    organized_folders: bool,
    family_defaults: dict[str, str] | None,
    country_context: str | None,
    document_context: str | None,
) -> tuple[list[BatchItem], list[int]]:
    models = [_normalize_context(model) for model in (models or [])]
    if any(model is None for model in models) or len(models) != len(set(models)):
        raise ValueError("Models must be nonblank and unique")
    normalized_country = _normalize_context(country_context)
    normalized_document = _normalize_context(document_context)
    if manifest_csv is not None:
        if any(
            (
                input_dir is not None,
                bool(models),
                material_type is not None,
                rubric_name is not None,
                organized_folders,
                bool(family_defaults),
                normalized_country is not None,
                normalized_document is not None,
            )
        ):
            raise ValueError("Manifest mode rejects folder, model, material, context, and family overrides")
        rows, disabled = _parse_manifest(manifest_csv)
        items: list[BatchItem] = []
        for order, row in enumerate(rows, start=1):
            material = resolve_material_type(row["material_type"], None)
            category = _normalize_context(row.get("category"))
            family = MATERIAL_REGISTRY[material].family
            if category is not None and category != family:
                raise ValueError(f"Manifest row {row['row_number']} category does not match {family}")
            relative = Path(row["pdf_path"].strip())
            pdf = relative if relative.is_absolute() else manifest_csv.parent / relative
            items.append(
                BatchItem(
                    order=order,
                    pdf_path=pdf,
                    material_type=material,
                    model=row["model"].strip(),
                    source=f"{manifest_csv.name}:row:{row['row_number']}",
                    country_context=_normalize_context(row.get("country_context")),
                    document_context=_normalize_context(row.get("document_context")),
                    output_label=_validate_label(row.get("output_label"), "output label"),
                )
            )
        _assign_identities(items)
        return items, disabled

    if input_dir is None or not input_dir.is_dir():
        raise FileNotFoundError(f"Input directory not found: {input_dir}")
    if not models:
        raise ValueError("At least one model is required")
    items = []
    if organized_folders:
        defaults = _family_defaults(family_defaults)
        order = 0
        for child in sorted((path for path in input_dir.iterdir() if path.is_dir()), key=lambda p: p.name):
            matches = sorted(
                (path for path in child.rglob(glob_pattern) if path.is_file()),
                key=lambda path: path.as_posix(),
            )
            if not matches:
                continue
            if child.name not in defaults:
                raise ValueError(f"Unknown material family folder: {child.name}")
            for pdf in matches:
                for model in models:
                    order += 1
                    items.append(
                        BatchItem(
                            order=order,
                            pdf_path=pdf,
                            material_type=defaults[child.name],
                            model=model,
                            source=pdf.relative_to(input_dir).as_posix(),
                            country_context=normalized_country,
                            document_context=normalized_document,
                        )
                    )
    else:
        material = resolve_material_type(material_type, rubric_name)
        matches = sorted(
            (path for path in input_dir.glob(glob_pattern) if path.is_file()),
            key=lambda path: path.as_posix(),
        )
        if not matches:
            raise FileNotFoundError(f"No files matched {glob_pattern!r} in {input_dir}")
        order = 0
        for pdf in matches:
            for model in models:
                order += 1
                items.append(
                    BatchItem(
                        order=order,
                        pdf_path=pdf,
                        material_type=material,
                        model=model,
                        source=pdf.relative_to(input_dir).as_posix(),
                        country_context=normalized_country,
                        document_context=normalized_document,
                    )
                )
    _assign_identities(items)
    return items, []


def _candidate_run_root(output_dir: Path, timestamp: datetime | None = None) -> Path:
    stamp = (timestamp or datetime.now(UTC)).strftime("%Y-%m-%dT%H-%M-%S.%fZ")
    base = output_dir / f"api-{API_TARGET_SHA[:12]}_{stamp}"
    if not base.exists():
        return base
    suffix = 1
    while (candidate := Path(f"{base}-{suffix}")).exists():
        suffix += 1
    return candidate


def _reserve_run_root(candidate: Path) -> Path:
    base = candidate
    suffix = 0
    while True:
        path = base if suffix == 0 else Path(f"{base}-{suffix}")
        try:
            path.mkdir(parents=True, exist_ok=False)
            return path.resolve()
        except FileExistsError:
            suffix += 1


def _item_paths(run_root: Path, item: BatchItem) -> tuple[Path, Path, Path, Path]:
    _validate_component(item.family, "material family")
    item_dir = run_root / item.family / f"{item.order:06d}-{item.digest_prefix}"
    resolved_root = run_root.resolve()
    resolved_item = item_dir.resolve()
    if resolved_root not in resolved_item.parents:
        raise ValueError("Item path escapes run root")
    return item_dir, item_dir / "result.json", item_dir / "score_report.txt", item_dir / "error.json"


def _append_event(path: Path, event: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(_canonical_json(event) + "\n")
        handle.flush()
        os.fsync(handle.fileno())


def _event(run_id: str, event: str, stage: str, item: BatchItem | None = None, **extra: Any) -> dict:
    value = {"timestamp_utc": _utc_now(), "event": event, "run_id": run_id, "stage": stage}
    if item is not None:
        value.update(
            {
                "item_id": item.item_id,
                "status": extra.pop("status", None),
                "error_stage": extra.pop("error_stage", None),
                "error_type": extra.pop("error_type", None),
                "error_message": extra.pop("error_message", None),
            }
        )
    value.update(extra)
    return value


def _base_summary_row(run_id: str, item: BatchItem) -> dict[str, Any]:
    return {
        "run_id": run_id,
        "order": item.order,
        "item_id": item.item_id,
        "status": None,
        "source": item.source,
        "output_label": item.output_label,
        "pdf_path": str(item.pdf_path),
        "pdf_sha256": item.pdf_sha256,
        "material_family": item.family,
        "material_type": item.material_type,
        "model": item.model,
        "model_config_sha256": item.model_config_sha256,
        "country_context": item.country_context,
        "country_context_hash": item.identity["country_context_hash"],
        "document_context_hash": item.identity["document_context_hash"],
        "failed_sections": [],
        "api_target_sha": API_TARGET_SHA,
        "cli_build_identity": _cli_build_identity(),
        "schema_version": SCHEMA_VERSION,
        "started_at_utc": None,
        "finished_at_utc": None,
        "result_path": None,
        "report_path": None,
        "error_path": None,
        "error_stage": None,
        "error_type": None,
        "error_message": None,
    }


def _write_summaries(run_root: Path, rows: list[dict[str, Any]]) -> None:
    _atomic_json(run_root / "batch_summary.json", rows)
    temporary = run_root / ".batch_summary.csv.tmp"
    try:
        with temporary.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=SUMMARY_FIELDS, extrasaction="raise")
            writer.writeheader()
            for row in rows:
                value = dict(row)
                value["failed_sections"] = _canonical_json(value["failed_sections"])
                writer.writerow({key: "" if value[key] is None else value[key] for key in SUMMARY_FIELDS})
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, run_root / "batch_summary.csv")
    except Exception:
        temporary.unlink(missing_ok=True)
        raise


def _load_resume(root: Path, items: list[BatchItem], plan_digest: str, overwrite: bool) -> dict[str, Any]:
    metadata_path = root / "run_metadata.json"
    if not root.is_dir() or not metadata_path.is_file():
        raise ValueError("resume_run must be an existing batch run root")
    metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
    expected = {
        "api_target_sha": API_TARGET_SHA,
        "cli_build_identity": _cli_build_identity(),
        "schema_version": SCHEMA_VERSION,
        "item_plan_digest": plan_digest,
    }
    for key, value in expected.items():
        if metadata.get(key) != value:
            raise ValueError(f"Resume metadata mismatch for {key}")
    for item in items:
        _, result_path, report_path, _ = _item_paths(root, item)
        item.action = (
            "rerun" if overwrite or not _complete_result(result_path, item.identity, report_path) else "skip"
        )
    return metadata


def evaluate_batch(
    *,
    input_dir: Path | None = None,
    models: list[str] | None = None,
    output_dir: Path | None = None,
    glob_pattern: str = "*.pdf",
    verbose: bool = True,
    overwrite: bool = False,
    material_type: str | None = None,
    rubric_name: str | None = None,
    document_context: str | None = None,
    country_context: str | None = None,
    manifest_csv: Path | None = None,
    dry_run: bool = False,
    organized_folders: bool = False,
    family_defaults: dict[str, str] | None = None,
    resume_run: Path | None = None,
    run_label: str | None = None,
) -> BatchExecutionResult:
    """Preflight, execute, summarize, and optionally resume one deterministic batch."""

    run_label = _validate_label(run_label, "run label")
    if resume_run is not None and (output_dir is not None or run_label is not None):
        raise ValueError("resume_run is mutually exclusive with output_dir and run_label")
    if overwrite and resume_run is None:
        raise ValueError("Batch overwrite is valid only with resume_run")
    manifest_csv = manifest_csv.resolve() if manifest_csv is not None else None
    if manifest_csv is not None and not manifest_csv.is_file():
        raise FileNotFoundError(f"Manifest not found: {manifest_csv}")
    items, disabled_rows = _plan_items(
        input_dir=input_dir,
        models=models,
        material_type=material_type,
        rubric_name=rubric_name,
        glob_pattern=glob_pattern,
        manifest_csv=manifest_csv,
        organized_folders=organized_folders,
        family_defaults=family_defaults,
        country_context=country_context,
        document_context=document_context,
    )
    if not items:
        raise ValueError("Batch has no enabled evaluation items")
    plan_value = [item.identity for item in items]
    plan_digest = _sha256_text(_canonical_json(plan_value))
    candidate = (
        resume_run.resolve() if resume_run is not None else _candidate_run_root(output_dir or Path("outputs"))
    )
    if resume_run is not None:
        _load_resume(candidate, items, plan_digest, overwrite)
    if dry_run:
        print(f"Run path: {candidate}")
        if run_label:
            print(f"Run label: {run_label}")
        for row in disabled_rows:
            print(f"Disabled manifest row: {row}")
        for item in items:
            print(
                _canonical_json(
                    {
                        "order": item.order,
                        "item_id": item.item_id,
                        "source_pdf": str(item.pdf_path),
                        "output_label": item.output_label,
                        "family": item.family,
                        "material_type": item.material_type,
                        "model": item.model,
                        "country_context": item.country_context,
                        "document_context": item.document_context,
                        "action": item.action,
                    }
                )
            )
        return BatchExecutionResult({}, run_root=candidate, rows=[], exit_code=0)

    run_root = candidate if resume_run is not None else _reserve_run_root(candidate)
    run_id = run_root.name
    log_path = run_root / "process_log.jsonl"
    if resume_run is None:
        metadata = {
            "run_id": run_id,
            "api_target_sha": API_TARGET_SHA,
            "cli_build_identity": _cli_build_identity(),
            "schema_version": SCHEMA_VERSION,
            "started_at_utc": _utc_now(),
            "selected_output_parent": str(run_root.parent),
            "run_label": run_label,
            "input_mode": "manifest" if manifest_csv else "organized" if organized_folders else "folder",
            "options": {
                "glob": glob_pattern,
                "verbose": verbose,
                "overwrite": overwrite,
            },
            "item_plan": [item.identity for item in items],
            "item_plan_digest": plan_digest,
        }
        _atomic_json(run_root / "run_metadata.json", metadata)
    _append_event(log_path, _event(run_id, "run_started", "execution"))

    rows: list[dict[str, Any]] = []
    counts: dict[str, dict[str, int]] = {}
    durable_failure = False
    for item in items:
        counts.setdefault(item.model, {"success": 0, "incomplete": 0, "failed": 0, "skipped": 0})
        row = _base_summary_row(run_id, item)
        item_dir, result_path, report_path, error_path = _item_paths(run_root, item)
        if item.action == "skip":
            row.update(
                {
                    "status": "skipped",
                    "finished_at_utc": _utc_now(),
                    "result_path": _relative_to(run_root, result_path),
                    "report_path": _relative_to(run_root, report_path),
                }
            )
            counts[item.model]["skipped"] += 1
            rows.append(row)
            continue
        item_dir.mkdir(parents=True, exist_ok=True)
        started = _utc_now()
        row["started_at_utc"] = started
        _append_event(log_path, _event(run_id, "item_started", "evaluation", item))
        try:
            _validate_pdf_pages_for_model(item.pdf_path, item.model)
            spec = MATERIAL_REGISTRY[item.material_type]
            result = evaluate_resource(
                pdf_path=item.pdf_path,
                model_name=item.model,
                verbose=verbose,
                document_context=item.document_context,
                country_context=item.country_context if spec.consumes_country_context else None,
                **spec.evaluator_config,
            )
            failed_sections = sorted(result.get("failed_sections") or [])
            status: OutcomeStatus = "incomplete" if failed_sections else "success"
            scores = calculate_scores_from_results(result, item.material_type)
            finished = _utc_now()
            payload = {
                **result,
                "status": status,
                "identity": item.identity,
                "item_id": item.item_id,
                "output_label": item.output_label,
                "material_type": item.material_type,
                "material_family": item.family,
                "model_config_sha256": item.model_config_sha256,
                "supplied_country_context": item.country_context,
                "document_context_hash": item.document_context_hash,
                "scores": scores_to_dict(scores),
                "started_at_utc": started,
                "finished_at_utc": finished,
                "schema_version": SCHEMA_VERSION,
            }
            report = _score_report(
                item_id=item.item_id,
                material_type=item.material_type,
                model=item.model,
                status=status,
                failed_sections=failed_sections,
                scores=scores,
            )
            _atomic_json(result_path, payload)
            _atomic_text(report_path, report)
            row.update(
                {
                    "status": status,
                    "failed_sections": failed_sections,
                    "finished_at_utc": finished,
                    "result_path": _relative_to(run_root, result_path),
                    "report_path": _relative_to(run_root, report_path),
                }
            )
            counts[item.model][status] += 1
            _append_event(log_path, _event(run_id, "item_finished", "artifacts", item, status=status))
        except Exception as exc:
            finished = _utc_now()
            error = {
                "status": "failed",
                "identity": item.identity,
                "item_id": item.item_id,
                "error_stage": "item_runtime",
                "error_type": type(exc).__name__,
                "error_message": str(exc),
                "started_at_utc": started,
                "finished_at_utc": finished,
            }
            try:
                _atomic_json(error_path, error)
                error_relative = _relative_to(run_root, error_path)
            except Exception as storage_exc:
                durable_failure = True
                error_relative = None
                print(f"Could not persist item failure for {item.item_id}: {storage_exc}", file=os.sys.stderr)
            row.update(
                {
                    "status": "failed",
                    "finished_at_utc": finished,
                    "error_path": error_relative,
                    "error_stage": "item_runtime",
                    "error_type": type(exc).__name__,
                    "error_message": str(exc),
                }
            )
            counts[item.model]["failed"] += 1
            try:
                _append_event(
                    log_path,
                    _event(
                        run_id,
                        "item_failed",
                        "item_runtime",
                        item,
                        status="failed",
                        error_stage="item_runtime",
                        error_type=type(exc).__name__,
                        error_message=str(exc),
                    ),
                )
            except Exception as log_exc:
                durable_failure = True
                print(f"Could not persist process log: {log_exc}", file=os.sys.stderr)
        rows.append(row)

    try:
        _write_summaries(run_root, rows)
        _append_event(log_path, _event(run_id, "summary_written", "summary"))
    except Exception as exc:
        durable_failure = True
        try:
            _append_event(log_path, _event(run_id, "summary_failed", "summary", error_message=str(exc)))
        except Exception:
            pass
        print(f"Could not write batch summaries: {exc}", file=os.sys.stderr)
    has_bad_item = any(row["status"] in {"failed", "incomplete"} for row in rows)
    exit_code = 1 if durable_failure or has_bad_item else 0
    _append_event(log_path, _event(run_id, "run_finished", "execution", exit_code=exit_code))
    return BatchExecutionResult(counts, run_root=run_root, rows=rows, exit_code=exit_code)


def load_config(path: Path) -> dict[str, Any]:
    with path.open(encoding="utf-8") as handle:
        data = yaml.safe_load(handle) if path.suffix.lower() in {".yaml", ".yml"} else json.load(handle)
    if not isinstance(data, dict):
        raise ValueError("Configuration must be a JSON/YAML object")
    return data
