"""CLI tests."""

import json
from pathlib import Path

import pytest
import typer
from typer.testing import CliRunner

from evaluate_material_cli import cmd
from evaluate_material_cli.runner import BatchExecutionResult, EvaluationOutcome


@pytest.fixture
def runner() -> CliRunner:
    return CliRunner()


def test_help_succeeds(runner: CliRunner) -> None:
    result = runner.invoke(cmd.app, ["--help"])
    assert result.exit_code == 0


def test_list_material_types_is_complete_and_deterministic(runner: CliRunner) -> None:
    result = runner.invoke(cmd.app, ["list-material-types"])
    assert result.exit_code == 0
    assert result.stdout.splitlines() == sorted(cmd.MATERIAL_REGISTRY)


def test_conflicting_material_aliases_fail_before_evaluation(runner: CliRunner, tmp_path: Path) -> None:
    pdf = tmp_path / "book.pdf"
    pdf.write_bytes(b"pdf")
    output = tmp_path / "out"
    result = runner.invoke(
        cmd.app,
        [
            "run-one",
            str(pdf),
            "--model",
            "gemini-3-flash",
            "--material-type",
            "storybook",
            "--rubric-name",
            "textbook",
            "--output-dir",
            str(output),
        ],
    )
    assert result.exit_code != 0
    assert not output.exists()


def test_run_one_invokes_runner(monkeypatch: pytest.MonkeyPatch, runner: CliRunner, tmp_path: Path) -> None:
    pdf_path = tmp_path / "book.pdf"
    pdf_path.write_bytes(b"%PDF-1.4\n%stub")
    output_path = tmp_path / "out.json"

    def fake_evaluate_one(**kwargs):
        assert kwargs["rubric_name"] == "storybook"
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
            "--rubric-name",
            "storybook",
            "--output-dir",
            str(tmp_path),
            "--quiet",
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
                "rubric_name": "textbook",
                "output_dir": str(tmp_path / "outputs"),
                "verbose": False,
            }
        ),
        encoding="utf-8",
    )

    called = {"value": False}

    def fake_evaluate_batch(**kwargs):
        called["value"] = True
        assert kwargs["rubric_name"] == "textbook"
        return BatchExecutionResult(
            {
                "gemini-3-flash": {
                    "success": 1,
                    "incomplete": 0,
                    "failed": 0,
                    "skipped": 0,
                }
            },
            run_root=tmp_path,
            rows=[],
            exit_code=0,
        )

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
        assert kwargs["rubric_name"] == "storybook"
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
            rubric_name="storybook",
        )


def test_main_calls_app(monkeypatch: pytest.MonkeyPatch) -> None:
    called = {"value": False}

    def fake_app() -> None:
        called["value"] = True

    monkeypatch.setattr(cmd, "app", fake_app)
    cmd.main()
    assert called["value"] is True


def test_family_default_parser_accepts_valid_and_rejects_invalid_values() -> None:
    assert cmd._parse_family_defaults(["storybook=storybook_decodable"]) == {
        "storybook": "storybook_decodable"
    }
    with pytest.raises(typer.BadParameter):
        cmd._parse_family_defaults(["storybook"])
    with pytest.raises(typer.BadParameter):
        cmd._parse_family_defaults(["=storybook"])
    with pytest.raises(typer.BadParameter):
        cmd._parse_family_defaults(["storybook=storybook", "storybook=storybook_decodable"])


def test_echo_batch_propagates_nonzero_exit(tmp_path: Path) -> None:
    result = BatchExecutionResult({}, run_root=None, rows=[], exit_code=1)
    with pytest.raises(typer.Exit):
        cmd._echo_batch(result)


def test_run_from_config_rejects_missing_file(runner: CliRunner, tmp_path: Path) -> None:
    result = runner.invoke(cmd.app, ["run-from-config", str(tmp_path / "missing.json")])
    assert result.exit_code != 0


def test_run_from_config_rejects_non_mapping_family_defaults(runner: CliRunner, tmp_path: Path) -> None:
    config = tmp_path / "config.json"
    config.write_text('{"mode":"batch","family_defaults":["x"]}', encoding="utf-8")
    result = runner.invoke(cmd.app, ["run-from-config", str(config)])
    assert result.exit_code != 0
