"""Typer CLI for rubric-based PDF evaluation at scale."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

import typer

from .base_scorer import MATERIAL_CONFIGS
from .criteria import MaterialType
from .runner import evaluate_batch, evaluate_one, load_config

BATCH_HELP = (
    "Use the provider's batch API (about half the cost; results can take minutes to hours). "
    "Supported for Anthropic, OpenAI and Google GenAI models."
)

app = typer.Typer(
    no_args_is_help=True,
    help="Run storybook, textbook, or lesson-plan evaluations on PDF files.",
)


@app.command("run-one")
def run_one(
    pdf_path: Annotated[Path, typer.Argument(help="Path to the PDF file")],
    model: Annotated[str, typer.Option("--model", "-m", help="Model name")],
    material_type: Annotated[
        MaterialType,
        typer.Option(
            "--material-type",
            "--rubric-name",
            help="Material type selects the rubric",
        ),
    ],
    output_dir: Annotated[
        Path,
        typer.Option("--output-dir", "-o", help="Directory to write JSON outputs"),
    ] = Path("outputs"),
    overwrite: Annotated[
        bool,
        typer.Option("--overwrite", help="Overwrite existing successful outputs"),
    ] = False,
    verbose: Annotated[bool, typer.Option("--verbose/--quiet", help="Show section-level progress")] = True,
    document_context: Annotated[
        str | None,
        typer.Option("--document-context", help="Extra context prepended to every section prompt"),
    ] = None,
    country_context: Annotated[
        str | None,
        typer.Option("--country-context", help="Selected country for country-dependent rubrics"),
    ] = None,
    batch: Annotated[bool, typer.Option("--batch", help=BATCH_HELP)] = False,
) -> None:
    """Run one PDF against one model."""
    if not pdf_path.exists():
        raise typer.BadParameter(f"PDF not found: {pdf_path}")

    outcome = evaluate_one(
        pdf_path=pdf_path,
        model_name=model,
        material_type=material_type,
        output_dir=output_dir,
        verbose=verbose,
        overwrite=overwrite,
        document_context=document_context,
        country_context=country_context,
        batch=batch,
    )

    if outcome.payload.get("status") == "skipped":
        typer.echo(f"Skipped existing result: {outcome.output_path}")
        return

    if outcome.success:
        typer.echo(f"Saved result: {outcome.output_path}")
    else:
        raise typer.Exit(code=1)


@app.command("run-batch")
def run_batch(
    input_dir: Annotated[Path, typer.Argument(help="Directory containing PDF files")],
    models: Annotated[
        list[str],
        typer.Option("--model", "-m", help="Model name (pass multiple times)", show_default=False),
    ],
    material_type: Annotated[
        MaterialType,
        typer.Option(
            "--material-type",
            "--rubric-name",
            help="Material type selects the rubric",
        ),
    ],
    output_dir: Annotated[
        Path,
        typer.Option("--output-dir", "-o", help="Directory to write JSON outputs"),
    ] = Path("outputs"),
    glob_pattern: Annotated[
        str, typer.Option("--glob", help="Glob pattern for matching PDF files")
    ] = "*.pdf",
    overwrite: Annotated[
        bool,
        typer.Option("--overwrite", help="Overwrite existing successful outputs"),
    ] = False,
    verbose: Annotated[bool, typer.Option("--verbose/--quiet", help="Show section-level progress")] = True,
    document_context: Annotated[
        str | None,
        typer.Option("--document-context", help="Extra context prepended to every section prompt"),
    ] = None,
    country_context: Annotated[
        str | None,
        typer.Option("--country-context", help="Selected country for country-dependent rubrics"),
    ] = None,
    batch: Annotated[bool, typer.Option("--batch", help=BATCH_HELP)] = False,
) -> None:
    """Run all matching PDFs in a directory against one or more models."""
    if not input_dir.exists():
        raise typer.BadParameter(f"Input directory not found: {input_dir}")
    if not models:
        raise typer.BadParameter("At least one --model must be provided")

    stats = evaluate_batch(
        input_dir=input_dir,
        models=models,
        material_type=material_type,
        output_dir=output_dir,
        glob_pattern=glob_pattern,
        verbose=verbose,
        overwrite=overwrite,
        document_context=document_context,
        country_context=country_context,
        batch=batch,
    )

    typer.echo("\nSummary")
    for model_name, counts in stats.items():
        typer.echo(
            f"{model_name}: success={counts['success']} failed={counts['failed']} skipped={counts['skipped']}"
        )


@app.command("run-from-config")
def run_from_config(
    config_file: Annotated[Path, typer.Argument(help="Path to JSON/YAML configuration file")],
) -> None:
    """Run from config. Supports mode=one or mode=batch."""
    config = load_config(config_file)
    mode = config.get("mode", "batch")
    material_type = config.get("material_type", config.get("rubric_name"))
    if material_type is None:
        raise typer.BadParameter("Config must include 'material_type'")
    if not isinstance(material_type, str) or material_type not in MATERIAL_CONFIGS:
        raise typer.BadParameter(f"Config 'material_type' must be one of: {', '.join(MATERIAL_CONFIGS)}")
    country_context = config.get("country_context")
    if country_context is not None and not isinstance(country_context, str):
        raise typer.BadParameter("Config 'country_context' must be a string or null")

    if mode == "one":
        run_one(
            pdf_path=Path(config["pdf_path"]),
            model=config["model"],
            material_type=material_type,
            output_dir=Path(config.get("output_dir", "outputs")),
            overwrite=bool(config.get("overwrite", False)),
            verbose=bool(config.get("verbose", True)),
            document_context=config.get("document_context"),
            country_context=country_context,
            batch=bool(config.get("batch", False)),
        )
        return

    if mode == "batch":
        run_batch(
            input_dir=Path(config["input_dir"]),
            models=list(config["models"]),
            material_type=material_type,
            output_dir=Path(config.get("output_dir", "outputs")),
            glob_pattern=config.get("glob", "*.pdf"),
            overwrite=bool(config.get("overwrite", False)),
            verbose=bool(config.get("verbose", True)),
            document_context=config.get("document_context"),
            country_context=country_context,
            batch=bool(config.get("batch", False)),
        )
        return

    raise typer.BadParameter("Config 'mode' must be 'one' or 'batch'")


def main() -> None:
    """Entrypoint function for packaging."""
    app()


if __name__ == "__main__":
    main()  # pragma: no cover
