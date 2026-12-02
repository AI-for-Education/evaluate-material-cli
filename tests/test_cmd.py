"""CLI tests."""

import json
from pathlib import Path

import pytest
import typer
from typer.testing import CliRunner

from evaluate_material_cli import cmd
from evaluate_material_cli.runner import EvaluationOutcome


@pytest.fixture
def runner() -> CliRunner:
    return CliRunner()


def test_help_succeeds(runner: CliRunner) -> None:
    result = runner.invoke(cmd.app, ["--help"])
    assert result.exit_code == 0


def test_run_one_invokes_runner(monkeypatch: pytest.MonkeyPatch, runner: CliRunner, tmp_path: Path) -> None:
    pdf_path = tmp_path / "book.pdf"
    pdf_path.write_bytes(b"%PDF-1.4\n%stub")
    output_path = tmp_path / "out.json"

    def fake_evaluate_one(**kwargs):
        assert kwargs["material_type"] == "storybook"
        assert kwargs["model_name"] == "gemini-3-flash"
        return EvaluationOutcome(success=True, output_path=output_path, payload={"sections": {}})

    monkeypatch.setattr(cmd, "evaluate_one", fake_evaluate_one)

    result = runner.invoke(
        cmd.app,
        [
            "run-one",
            str(pdf_path),
            "--model",
            "gemini-3-flash",
            "--material-type",
            "storybook",
            "--output-dir",
            str(tmp_path),
            "--quiet",
        ],
    )

    assert result.exit_code == 0


def test_run_one_accepts_legacy_lesson_plan_material(
    monkeypatch: pytest.MonkeyPatch, runner: CliRunner, tmp_path: Path
) -> None:
    pdf_path = tmp_path / "lesson.pdf"
    pdf_path.write_bytes(b"%PDF-1.4\n%stub")

    def fake_evaluate_one(**kwargs):
        assert kwargs["material_type"] == "lesson_plan"
        return EvaluationOutcome(success=True, output_path=tmp_path / "out.json", payload={"sections": {}})

    monkeypatch.setattr(cmd, "evaluate_one", fake_evaluate_one)
    result = runner.invoke(
        cmd.app,
        [
            "run-one",
            str(pdf_path),
            "--model",
            "gemini-3-flash",
            "--material-type",
            "lesson_plan",
        ],
    )

    assert result.exit_code == 0


def test_run_from_config_batch(monkeypatch: pytest.MonkeyPatch, runner: CliRunner, tmp_path: Path) -> None:
    input_dir = tmp_path / "input"
    input_dir.mkdir()

    config_path = tmp_path / "config.json"
    config_path.write_text(
        json.dumps(
            {
                "mode": "batch",
                "input_dir": str(input_dir),
                "models": ["gemini-3-flash"],
                "material_type": "textbook_numeracy_teacher_mediated",
                "country_context": "Kenya",
                "output_dir": str(tmp_path / "outputs"),
                "verbose": False,
            }
        ),
        encoding="utf-8",
    )

    called = {"value": False}

    def fake_evaluate_batch(**kwargs):
        called["value"] = True
        assert kwargs["material_type"] == "textbook_numeracy_teacher_mediated"
        assert kwargs["country_context"] == "Kenya"
        return {"gemini-3-flash": {"success": 1, "failed": 0, "skipped": 0}}

    monkeypatch.setattr(cmd, "evaluate_batch", fake_evaluate_batch)

    result = runner.invoke(cmd.app, ["run-from-config", str(config_path)])

    assert result.exit_code == 0
    assert called["value"] is True


def test_run_batch_requires_models(runner: CliRunner, tmp_path: Path) -> None:
    result = runner.invoke(
        cmd.app,
        ["run-batch", str(tmp_path), "--rubric-name", "storybook"],
    )
    assert result.exit_code != 0


@pytest.mark.parametrize("material_type", ["storybook_informational_child", "storybook_informational_adult"])
def test_run_one_passes_new_rubric_and_country(
    material_type: str, monkeypatch: pytest.MonkeyPatch, runner: CliRunner, tmp_path: Path
) -> None:
    pdf_path = tmp_path / "book.pdf"
    pdf_path.write_bytes(b"%PDF-1.4\n%stub")

    def fake_evaluate_one(**kwargs):
        assert kwargs["material_type"] == material_type
        assert kwargs["country_context"] == "Kenya"
        assert kwargs["document_context"] == "Grade 1 reading book"
        return EvaluationOutcome(success=True, output_path=tmp_path / "out.json", payload={})

    monkeypatch.setattr(cmd, "evaluate_one", fake_evaluate_one)
    result = runner.invoke(
        cmd.app,
        [
            "run-one",
            str(pdf_path),
            "--model",
            "gemini-3-flash",
            "--rubric-name",
            material_type,
            "--country-context",
            "Kenya",
            "--document-context",
            "Grade 1 reading book",
        ],
    )
    assert result.exit_code == 0, result.output


def test_run_from_config_invalid_mode(runner: CliRunner, tmp_path: Path) -> None:
    config_path = tmp_path / "config.json"
    config_path.write_text('{"mode":"invalid"}', encoding="utf-8")
    result = runner.invoke(cmd.app, ["run-from-config", str(config_path)])
    assert result.exit_code != 0


def test_run_one_missing_pdf_exits_nonzero(runner: CliRunner, tmp_path: Path) -> None:
    result = runner.invoke(
        cmd.app,
        [
            "run-one",
            str(tmp_path / "missing.pdf"),
            "--model",
            "gemini-3-flash",
            "--rubric-name",
            "storybook",
        ],
    )
    assert result.exit_code != 0


def test_run_one_failure_exits_nonzero(
    monkeypatch: pytest.MonkeyPatch, runner: CliRunner, tmp_path: Path
) -> None:
    pdf_path = tmp_path / "book.pdf"
    pdf_path.write_bytes(b"%PDF-1.4\\n%stub")

    def fake_evaluate_one(**_kwargs):
        return EvaluationOutcome(success=False, output_path=tmp_path / "x.json", payload={"error": "x"})

    monkeypatch.setattr(cmd, "evaluate_one", fake_evaluate_one)
    result = runner.invoke(
        cmd.app,
        [
            "run-one",
            str(pdf_path),
            "--model",
            "gemini-3-flash",
            "--rubric-name",
            "storybook",
        ],
    )
    assert result.exit_code != 0


def test_run_batch_missing_input_dir_exits_nonzero(runner: CliRunner, tmp_path: Path) -> None:
    result = runner.invoke(
        cmd.app,
        [
            "run-batch",
            str(tmp_path / "missing"),
            "--model",
            "gemini-3-flash",
            "--rubric-name",
            "storybook",
        ],
    )
    assert result.exit_code != 0


def test_run_one_skipped_path(monkeypatch: pytest.MonkeyPatch, runner: CliRunner, tmp_path: Path) -> None:
    pdf_path = tmp_path / "book.pdf"
    pdf_path.write_bytes(b"%PDF-1.4\\n%stub")

    def fake_evaluate_one(**_kwargs):
        return EvaluationOutcome(success=True, output_path=tmp_path / "x.json", payload={"status": "skipped"})

    monkeypatch.setattr(cmd, "evaluate_one", fake_evaluate_one)
    result = runner.invoke(
        cmd.app,
        [
            "run-one",
            str(pdf_path),
            "--model",
            "gemini-3-flash",
            "--rubric-name",
            "storybook",
        ],
    )
    assert result.exit_code == 0


def test_run_from_config_one_mode(monkeypatch: pytest.MonkeyPatch, runner: CliRunner, tmp_path: Path) -> None:
    pdf_path = tmp_path / "book.pdf"
    pdf_path.write_bytes(b"%PDF-1.4\\n%stub")
    config_path = tmp_path / "config.json"
    config_path.write_text(
        json.dumps(
            {
                "mode": "one",
                "pdf_path": str(pdf_path),
                "model": "gemini-3-flash",
                "rubric_name": "storybook",
                "verbose": False,
            }
        ),
        encoding="utf-8",
    )

    called = {"value": False}

    def fake_evaluate_one(**kwargs):
        called["value"] = True
        assert kwargs["material_type"] == "storybook"
        return EvaluationOutcome(success=True, output_path=tmp_path / "x.json", payload={"sections": {}})

    monkeypatch.setattr(cmd, "evaluate_one", fake_evaluate_one)
    result = runner.invoke(cmd.app, ["run-from-config", str(config_path)])
    assert result.exit_code == 0
    assert called["value"] is True


def test_run_batch_function_rejects_empty_models(tmp_path: Path) -> None:
    with pytest.raises(typer.BadParameter):
        cmd.run_batch(
            input_dir=tmp_path,
            models=[],
            material_type="storybook",
        )


def test_main_calls_app(monkeypatch: pytest.MonkeyPatch) -> None:
    called = {"value": False}

    def fake_app() -> None:
        called["value"] = True

    monkeypatch.setattr(cmd, "app", fake_app)
    cmd.main()
    assert called["value"] is True
