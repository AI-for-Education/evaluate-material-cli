"""Exercise CLI commands through evaluation, scoring, and saved reports."""

import json
from itertools import product
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
import yaml
from pypdf import PdfWriter
from typer.testing import CliRunner

from evaluate_material_cli import base_scorer, cmd
from evaluate_material_cli.criteria import (
    CRITERIA_LOADERS,
    LEGACY_MATERIAL_TYPES,
    SELECTED_COUNTRY_CONTEXT_TYPES,
    CriterionType,
    MaterialType,
    load_criteria,
)


@pytest.fixture
def model_provider(material_type: MaterialType, monkeypatch: pytest.MonkeyPatch) -> Mock:
    answers = {}
    for section_name, section in load_criteria(material_type).items():
        for criterion in section.criteria:
            if section_name in {"Bias", "Factual Accuracy"}:
                response = "No" if material_type == "textbook" else "Yes"
            else:
                response = "No" if criterion.criterion_type == CriterionType.FAIL_CONDITION else "Yes"
            answer = {"response": response, "justification": "Synthetic provider response"}
            if section.requires_severity:
                answer["severity"] = None
            answers[criterion.id] = answer

    def respond(messages, *, response_schema, max_tokens):
        assert len(messages) == 1
        assert len(messages[0].Documents) == 1
        assert max_tokens > 0
        if response_schema is base_scorer.GatingQuestionResult:
            data = {"country_context_known": "Yes", "country_context": "Kenya"}
        else:
            data = {criterion_id: answers[criterion_id] for criterion_id in response_schema.model_fields}
        response_schema.model_validate(data)
        return SimpleNamespace(Message=json.dumps(data))

    provider = Mock()
    provider.call.side_effect = respond
    monkeypatch.setattr(base_scorer, "get_caller", Mock(return_value=provider))
    return provider


def _write_pdf(path: Path) -> None:
    writer = PdfWriter()
    writer.add_blank_page(width=72, height=72)
    writer.write(path)


@pytest.mark.parametrize("material_type", CRITERIA_LOADERS)
@pytest.mark.parametrize("country", ["", "  Kenya  "])
def test_run_one_saves_complete_report_for_every_rubric(
    material_type: MaterialType, country: str, model_provider: Mock, tmp_path: Path
) -> None:
    pdf = tmp_path / "lesson.pdf"
    _write_pdf(pdf)
    output_dir = tmp_path / "reports"
    arguments = [
        "run-one",
        str(pdf),
        "--model",
        "gemini-3-flash",
        "--material-type",
        material_type,
        "--output-dir",
        str(output_dir),
        "--document-context",
        "Grade 1 teacher guide",
        "--quiet",
    ]
    if country:
        arguments.extend(["--country-context", country])

    result = CliRunner().invoke(cmd.app, arguments)

    assert result.exit_code == 0, result.output
    report_path = output_dir / f"lesson_{material_type}_gemini-3-flash.json"
    report = json.loads(report_path.read_text(encoding="utf-8"))
    assert report["material_type"] == material_type
    assert report["failed_sections"] == []
    assert report["scores"]["final_score"] == 100.0
    assert report["evaluated_at"]
    assert model_provider.call.call_count > 0
    definitions = load_criteria(material_type)
    assert set(report["sections"]) == set(definitions)
    for section_name, section in definitions.items():
        rows = report["sections"][section_name]
        assert [row["criterion_id"] for row in rows] == [criterion.id for criterion in section.criteria]
        assert [row["question"] for row in rows] == [criterion.question for criterion in section.criteria]
        assert all(row["justification"].strip() for row in rows)

    if material_type in LEGACY_MATERIAL_TYPES:
        assert report["gating"]
    else:
        expected_country = "Kenya" if country and material_type in SELECTED_COUNTRY_CONTEXT_TYPES else None
        assert report["country_context"] == expected_country
        assert report["gating"] == {}
        prompts = [call.args[0][0].Message for call in model_provider.call.call_args_list]
        expected_prefix = "Selected country context: Kenya\n\n" if expected_country else ""
        assert all(prompt.startswith(expected_prefix + "Grade 1 teacher guide\n\n") for prompt in prompts)
        if not country and material_type in SELECTED_COUNTRY_CONTEXT_TYPES:
            country_section = next(
                name
                for name in (
                    "Cultural Relevancy",
                    "Topical Relevancy",
                    "Cultural Relevance and Representation",
                )
                if name in definitions
            )
            assert {row["response"] for row in report["sections"][country_section]} == {"N/A"}
            assert report["scores"]["section_scores"][country_section]["score"] is None
            assert country_section in report["scores"]["sections_excluded_as_na"]
            if material_type.startswith("lesson_plan_"):
                assert {
                    row["criterion_id"]
                    for row in report["sections"]["Use of Visual Aids"]
                    if row["response"] == "N/A"
                } == {"visual_aids_3", "visual_aids_fail_2"}

    first_rows = next(iter(report["sections"].values()))
    del first_rows[0]["justification"]
    report_path.write_text(json.dumps(report), encoding="utf-8")
    previous_calls = model_provider.call.call_count

    refreshed = CliRunner().invoke(cmd.app, arguments)

    assert refreshed.exit_code == 0, refreshed.output
    assert model_provider.call.call_count > previous_calls
    updated = json.loads(report_path.read_text(encoding="utf-8"))
    assert all(row["justification"].strip() for rows in updated["sections"].values() for row in rows)


@pytest.mark.parametrize("material_type", ["lesson_plan_numeracy"])
@pytest.mark.parametrize("mode", ["one", "batch"])
@pytest.mark.parametrize("suffix", ["json", "yaml"])
def test_config_commands_save_reports_and_reuse_completed_results(
    material_type: MaterialType, mode: str, suffix: str, model_provider: Mock, tmp_path: Path
) -> None:
    input_dir = tmp_path / "input"
    input_dir.mkdir()
    pdf = input_dir / "lesson.pdf"
    _write_pdf(pdf)
    output_dir = tmp_path / "reports"
    config = {
        "mode": mode,
        "material_type": material_type,
        "output_dir": str(output_dir),
        "country_context": "Kenya",
        "document_context": "Grade 1 teacher guide",
        "verbose": False,
    }
    pdf_paths = [pdf]
    models = ["gemini-3-flash"]
    if mode == "batch":
        other_pdf = input_dir / "other.pdf"
        _write_pdf(other_pdf)
        pdf_paths.append(other_pdf)
        models.append("claude-sonnet-4-6")
        config.update(input_dir=str(input_dir), models=models)
    else:
        config.update(pdf_path=str(pdf), model=models[0])
    config_path = tmp_path / f"config.{suffix}"
    config_path.write_text(
        json.dumps(config) if suffix == "json" else yaml.safe_dump(config), encoding="utf-8"
    )
    cli = CliRunner()

    result = cli.invoke(cmd.app, ["run-from-config", str(config_path)])

    assert result.exit_code == 0, result.output
    reports = [json.loads(path.read_text(encoding="utf-8")) for path in output_dir.glob("*.json")]
    assert {(report["pdf_path"], report["model"]) for report in reports} == set(
        product(map(str, pdf_paths), models)
    )
    assert all(report["country_context"] == "Kenya" for report in reports)
    assert all(report["scores"]["final_score"] == 100.0 for report in reports)
    assert all(report["failed_sections"] == [] for report in reports)
    assert all(
        row["justification"].strip()
        for report in reports
        for rows in report["sections"].values()
        for row in rows
    )
    calls_before_reuse = model_provider.call.call_count

    repeated = cli.invoke(cmd.app, ["run-from-config", str(config_path)])

    assert repeated.exit_code == 0, repeated.output
    assert model_provider.call.call_count == calls_before_reuse


@pytest.mark.parametrize("material_type", ["textbook_numeracy_teacher_mediated"])
def test_run_batch_accepts_repeated_models_and_saves_each_report(
    material_type: MaterialType, model_provider: Mock, tmp_path: Path
) -> None:
    input_dir = tmp_path / "input"
    input_dir.mkdir()
    for filename in ("first.pdf", "second.pdf"):
        _write_pdf(input_dir / filename)
    output_dir = tmp_path / "reports"

    result = CliRunner().invoke(
        cmd.app,
        [
            "run-batch",
            str(input_dir),
            "--model",
            "gemini-3-flash",
            "--model",
            "claude-sonnet-4-6",
            "--material-type",
            material_type,
            "--country-context",
            "Kenya",
            "--output-dir",
            str(output_dir),
            "--quiet",
        ],
    )

    assert result.exit_code == 0, result.output
    reports = [json.loads(path.read_text(encoding="utf-8")) for path in output_dir.glob("*.json")]
    assert {(Path(report["pdf_path"]).name, report["model"]) for report in reports} == set(
        product(("first.pdf", "second.pdf"), ("gemini-3-flash", "claude-sonnet-4-6"))
    )
    assert all(report["failed_sections"] == [] for report in reports)
    assert all(report["scores"]["final_score"] == 100.0 for report in reports)
    assert model_provider.call.call_count > 0
