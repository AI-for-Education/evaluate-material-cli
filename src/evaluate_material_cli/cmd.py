"""Typer command surface for local material evaluation."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Annotated, Any

import typer

from .runner import (
    MATERIAL_REGISTRY,
    BatchExecutionResult,
    EvaluationOutcome,
    evaluate_batch,
    evaluate_one,
    load_config,
)

app = typer.Typer(no_args_is_help=True, help="Evaluate educational PDFs locally and in batches.")


def _echo_one(outcome: EvaluationOutcome) -> None:
    status = outcome.payload.get("status")
    if status == "skipped":
        typer.echo(f"Skipped existing result: {outcome.output_path}")
        return
    if outcome.report_path is not None and outcome.report_path.exists():
        typer.echo(outcome.report_path.read_text(encoding="utf-8"))
    typer.echo(f"Saved result: {outcome.output_path}")
    if status in {"failed", "incomplete"} or not outcome.success:
        raise typer.Exit(code=1)


def _parse_family_defaults(values: list[str] | None) -> dict[str, str]:
    result: dict[str, str] = {}
    for value in values or []:
        if "=" not in value:
            raise typer.BadParameter("--family-default must use FAMILY=MATERIAL")
        family, material = (part.strip() for part in value.split("=", 1))
        if not family or not material or family in result:
            raise typer.BadParameter("Family defaults must be nonblank and unique")
        result[family] = material
    return result


def _echo_batch(result: BatchExecutionResult) -> None:
    if result.run_root is not None:
        typer.echo(f"Run root: {result.run_root}")
    typer.echo("Summary")
    for model, counts in result.items():
        typer.echo(
            f"{model}: success={counts['success']} incomplete={counts['incomplete']} "
            f"failed={counts['failed']} skipped={counts['skipped']}"
        )
    if result.exit_code:
        raise typer.Exit(code=result.exit_code)


@app.command("list-material-types")
def list_material_types() -> None:
    """Print every supported material registry key in deterministic order."""

    for material in sorted(MATERIAL_REGISTRY):
        typer.echo(material)


@app.command("run-one")
def run_one(
    pdf_path: Annotated[Path, typer.Argument(help="Path to the PDF file")],
    model: Annotated[str, typer.Option("--model", "-m", help="Model name")],
    material_type: Annotated[
        str | None,
        typer.Option("--material-type", help="Canonical material type"),
    ] = None,
    rubric_name: Annotated[
        str | None,
        typer.Option("--rubric-name", help="Compatibility alias for --material-type"),
    ] = None,
    output_dir: Annotated[
        Path,
        typer.Option("--output-dir", "-o", help="Directory to write outputs"),
    ] = Path("outputs"),
    overwrite: Annotated[bool, typer.Option("--overwrite", help="Rerun an exact successful item")] = False,
    verbose: Annotated[bool, typer.Option("--verbose/--quiet", help="Show section progress")] = True,
    document_context: Annotated[
        str | None,
        typer.Option("--document-context", help="Extra document context"),
    ] = None,
    country_context: Annotated[
        str | None,
        typer.Option("--country-context", help="Selected country context"),
    ] = None,
) -> None:
    """Run one PDF against one explicitly selected model."""

    if not pdf_path.is_file():
        raise typer.BadParameter(f"PDF not found: {pdf_path}")
    try:
        outcome = evaluate_one(
            pdf_path=pdf_path,
            model_name=model,
            material_type=material_type,
            rubric_name=rubric_name,
            output_dir=output_dir,
            verbose=verbose,
            overwrite=overwrite,
            document_context=document_context,
            country_context=country_context,
        )
    except (FileNotFoundError, ValueError) as exc:
        raise typer.BadParameter(str(exc)) from exc
    _echo_one(outcome)


@app.command("run-batch")
def run_batch(
    input_dir: Annotated[
        Path | None,
        typer.Argument(help="Directory containing PDFs; omit for manifest mode"),
    ] = None,
    models: Annotated[
        list[str] | None,
        typer.Option("--model", "-m", help="Model name; repeat for multiple models"),
    ] = None,
    material_type: Annotated[
        str | None,
        typer.Option("--material-type", help="Canonical material type"),
    ] = None,
    rubric_name: Annotated[
        str | None,
        typer.Option("--rubric-name", help="Compatibility alias for --material-type"),
    ] = None,
    output_dir: Annotated[
        Path | None,
        typer.Option("--output-dir", "-o", help="Parent for a fresh batch run"),
    ] = None,
    glob_pattern: Annotated[str, typer.Option("--glob", help="PDF glob pattern")] = "*.pdf",
    overwrite: Annotated[bool, typer.Option("--overwrite", help="Rerun successes in a resumed run")] = False,
    verbose: Annotated[bool, typer.Option("--verbose/--quiet", help="Show section progress")] = True,
    document_context: Annotated[str | None, typer.Option("--document-context")] = None,
    country_context: Annotated[str | None, typer.Option("--country-context")] = None,
    manifest_csv: Annotated[Path | None, typer.Option("--manifest-csv")] = None,
    dry_run: Annotated[bool, typer.Option("--dry-run")] = False,
    organized_folders: Annotated[bool, typer.Option("--organized-folders")] = False,
    family_default: Annotated[
        list[str] | None,
        typer.Option("--family-default", help="Repeat FAMILY=MATERIAL"),
    ] = None,
    resume_run: Annotated[Path | None, typer.Option("--resume-run")] = None,
    run_label: Annotated[str | None, typer.Option("--run-label")] = None,
) -> None:
    """Run a deterministic folder, organized-folder, manifest, or resumed batch."""

    try:
        result = evaluate_batch(
            input_dir=input_dir,
            models=models,
            material_type=material_type,
            rubric_name=rubric_name,
            output_dir=output_dir,
            glob_pattern=glob_pattern,
            overwrite=overwrite,
            verbose=verbose,
            document_context=document_context,
            country_context=country_context,
            manifest_csv=manifest_csv,
            dry_run=dry_run,
            organized_folders=organized_folders,
            family_defaults=_parse_family_defaults(family_default),
            resume_run=resume_run,
            run_label=run_label,
        )
    except (FileNotFoundError, ValueError, json.JSONDecodeError) as exc:
        raise typer.BadParameter(str(exc)) from exc
    _echo_batch(result)


def _config_value(config: dict[str, Any], canonical: str, legacy: str) -> tuple[Any, Any]:
    return config.get(canonical), config.get(legacy)


@app.command("run-from-config")
def run_from_config(
    config_file: Annotated[Path, typer.Argument(help="Path to JSON/YAML configuration")],
) -> None:
    """Run mode=one or mode=batch from JSON or YAML."""

    try:
        config = load_config(config_file)
    except (OSError, ValueError) as exc:
        raise typer.BadParameter(str(exc)) from exc
    mode = config.get("mode", "batch")
    material, rubric = _config_value(config, "material_type", "rubric_name")
    if mode == "one":
        try:
            outcome = evaluate_one(
                pdf_path=Path(config["pdf_path"]),
                model_name=config["model"],
                material_type=material,
                rubric_name=rubric,
                output_dir=Path(config.get("output_dir", "outputs")),
                overwrite=bool(config.get("overwrite", False)),
                verbose=bool(config.get("verbose", True)),
                document_context=config.get("document_context"),
                country_context=config.get("country_context"),
            )
        except (KeyError, FileNotFoundError, ValueError) as exc:
            raise typer.BadParameter(str(exc)) from exc
        _echo_one(outcome)
        return
    if mode == "batch":
        family_defaults = config.get("family_defaults") or {}
        if not isinstance(family_defaults, dict):
            raise typer.BadParameter("family_defaults must be a mapping")
        try:
            result = evaluate_batch(
                input_dir=Path(config["input_dir"]) if config.get("input_dir") is not None else None,
                models=list(config.get("models") or []),
                material_type=material,
                rubric_name=rubric,
                output_dir=Path(config["output_dir"]) if "output_dir" in config else None,
                glob_pattern=config.get("glob", "*.pdf"),
                overwrite=bool(config.get("overwrite", False)),
                verbose=bool(config.get("verbose", True)),
                document_context=config.get("document_context"),
                country_context=config.get("country_context"),
                manifest_csv=Path(config["manifest_csv"]) if config.get("manifest_csv") else None,
                dry_run=bool(config.get("dry_run", False)),
                organized_folders=bool(config.get("organized_folders", False)),
                family_defaults={str(key): str(value) for key, value in family_defaults.items()},
                resume_run=Path(config["resume_run"]) if config.get("resume_run") else None,
                run_label=config.get("run_label"),
            )
        except (KeyError, OSError, ValueError) as exc:
            raise typer.BadParameter(str(exc)) from exc
        _echo_batch(result)
        return
    raise typer.BadParameter("Config 'mode' must be 'one' or 'batch'")


def main() -> None:
    app()


if __name__ == "__main__":
    main()  # pragma: no cover
