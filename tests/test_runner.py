"""Runner tests for batch execution helpers."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from evaluate_material_cli import runner


class _FakePdfReader:
    def __init__(self, _path: Path):
        self.pages = [object(), object(), object()]


def test_load_supported_models_missing(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(runner, "SUPPORTED_MODELS_PATH", tmp_path / "missing.yaml")
    assert runner._load_supported_models() == {}


def test_load_supported_models_valid_and_invalid(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    valid = tmp_path / "supported.yaml"
    valid.write_text("m:\n  max_pages: 100\n", encoding="utf-8")
    monkeypatch.setattr(runner, "SUPPORTED_MODELS_PATH", valid)
    assert "m" in runner._load_supported_models()

    invalid = tmp_path / "invalid.yaml"
    invalid.write_text("- item\n", encoding="utf-8")
    monkeypatch.setattr(runner, "SUPPORTED_MODELS_PATH", invalid)
    assert runner._load_supported_models() == {}


def test_validate_pdf_pages_for_model_raises(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    pdf = tmp_path / "book.pdf"
    pdf.write_text("x", encoding="utf-8")

    monkeypatch.setattr(runner, "_load_supported_models", lambda: {"m": {"max_pages": 2}})
    monkeypatch.setattr(runner, "PdfReader", _FakePdfReader)

    with pytest.raises(ValueError):
        runner._validate_pdf_pages_for_model(pdf, "m")


def test_validate_pdf_pages_early_returns(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    pdf = tmp_path / "book.pdf"
    pdf.write_text("x", encoding="utf-8")

    class ShouldNotBeCalled:
        def __init__(self, *_args, **_kwargs):
            raise AssertionError("PdfReader should not be called")

    monkeypatch.setattr(runner, "PdfReader", ShouldNotBeCalled)

    monkeypatch.setattr(runner, "_load_supported_models", lambda: {})
    with pytest.raises(ValueError, match="Unsupported model"):
        runner._validate_pdf_pages_for_model(pdf, "missing")

    monkeypatch.setattr(runner, "_load_supported_models", lambda: {"m": {"max_pages": "many"}})
    runner._validate_pdf_pages_for_model(pdf, "m")


def test_is_successful_result_variants(tmp_path: Path) -> None:
    missing = tmp_path / "missing.json"
    assert runner.is_successful_result(missing) is False

    invalid = tmp_path / "invalid.json"
    invalid.write_text("nope", encoding="utf-8")
    assert runner.is_successful_result(invalid) is False

    error_result = tmp_path / "error.json"
    error_result.write_text(json.dumps({"error": "x", "sections": {}}), encoding="utf-8")
    assert runner.is_successful_result(error_result) is False

    good = tmp_path / "ok.json"
    good.write_text(json.dumps({"sections": {"A": []}}), encoding="utf-8")
    assert runner.is_successful_result(good) is True


def test_evaluate_one_skips_existing(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    pdf = tmp_path / "book.pdf"
    pdf.write_text("x", encoding="utf-8")

    monkeypatch.setattr(runner, "_complete_result", lambda *_args: True)

    outcome = runner.evaluate_one(
        pdf_path=pdf,
        model_name="gemini-3-flash",
        rubric_name="storybook",
        output_dir=tmp_path,
        verbose=False,
        overwrite=False,
    )

    assert outcome.success is True
    assert outcome.payload["status"] == "skipped"


def test_evaluate_one_success_writes_file(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    pdf = tmp_path / "book.pdf"
    pdf.write_text("x", encoding="utf-8")

    monkeypatch.setattr(runner, "is_successful_result", lambda _path: False)
    monkeypatch.setattr(runner, "_validate_pdf_pages_for_model", lambda *_: None)

    def fake_eval_resource(**_kwargs):
        return {"pdf_path": str(pdf), "model": "gemini-3-flash", "sections": {"A": []}}

    monkeypatch.setattr(runner, "evaluate_resource", fake_eval_resource)
    monkeypatch.setattr(runner, "calculate_scores_from_results", lambda *_: object())
    monkeypatch.setattr(runner, "scores_to_dict", lambda *_: {"final_score": 99.0})
    monkeypatch.setattr(runner, "_score_report", lambda **_kwargs: "report")

    outcome = runner.evaluate_one(
        pdf_path=pdf,
        model_name="gemini-3-flash",
        rubric_name="storybook",
        output_dir=tmp_path,
        verbose=False,
        overwrite=True,
    )

    assert outcome.success is True
    assert outcome.payload["scores"]["final_score"] == 99.0
    assert outcome.output_path.exists()


def test_evaluate_one_failure_writes_error(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    pdf = tmp_path / "book.pdf"
    pdf.write_text("x", encoding="utf-8")

    monkeypatch.setattr(runner, "is_successful_result", lambda _path: False)
    monkeypatch.setattr(runner, "_validate_pdf_pages_for_model", lambda *_: None)

    def fake_eval_resource(**_kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr(runner, "evaluate_resource", fake_eval_resource)

    outcome = runner.evaluate_one(
        pdf_path=pdf,
        model_name="gemini-3-flash",
        rubric_name="textbook",
        output_dir=tmp_path,
        verbose=False,
        overwrite=True,
    )

    assert outcome.success is False
    assert outcome.payload["error_type"] == "RuntimeError"


def test_evaluate_batch_and_stats(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    input_dir = tmp_path / "in"
    input_dir.mkdir()
    (input_dir / "a.pdf").write_text("a", encoding="utf-8")
    (input_dir / "b.pdf").write_text("b", encoding="utf-8")

    calls: list[tuple[str, str]] = []

    def fake_eval_resource(**kwargs):
        calls.append((Path(kwargs["pdf_path"]).name, kwargs["model_name"]))
        if kwargs["model_name"] == "gemini-3-flash":
            return {"sections": {"A": []}, "failed_sections": []}
        raise ValueError("item failure")

    monkeypatch.setattr(runner, "evaluate_resource", fake_eval_resource)
    monkeypatch.setattr(runner, "_validate_pdf_pages_for_model", lambda *_args: None)
    monkeypatch.setattr(runner, "calculate_scores_from_results", lambda *_args: object())
    monkeypatch.setattr(runner, "scores_to_dict", lambda *_args: {"final_score": 99.0})
    monkeypatch.setattr(runner, "_score_report", lambda **_kwargs: "report")

    stats = runner.evaluate_batch(
        input_dir=input_dir,
        models=["gemini-3-flash", "gpt-5-mini-2025-08-07-medium"],
        rubric_name="storybook",
        output_dir=tmp_path / "out",
        glob_pattern="*.pdf",
        verbose=False,
        overwrite=False,
    )

    assert len(calls) == 4
    assert stats["gemini-3-flash"] == {
        "success": 2,
        "incomplete": 0,
        "failed": 0,
        "skipped": 0,
    }
    assert stats["gpt-5-mini-2025-08-07-medium"] == {
        "success": 0,
        "incomplete": 0,
        "failed": 2,
        "skipped": 0,
    }


def test_evaluate_batch_no_files(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        runner.evaluate_batch(
            input_dir=tmp_path,
            models=["m1"],
            rubric_name="storybook",
            output_dir=tmp_path / "out",
            glob_pattern="*.pdf",
            verbose=False,
            overwrite=False,
        )


def test_load_config_json_and_yaml_and_invalid(tmp_path: Path) -> None:
    j = tmp_path / "c.json"
    j.write_text('{"mode":"one"}', encoding="utf-8")
    assert runner.load_config(j)["mode"] == "one"

    y = tmp_path / "c.yaml"
    y.write_text("mode: batch\n", encoding="utf-8")
    assert runner.load_config(y)["mode"] == "batch"

    bad = tmp_path / "bad.yaml"
    bad.write_text("- 1\n- 2\n", encoding="utf-8")
    with pytest.raises(ValueError):
        runner.load_config(bad)
