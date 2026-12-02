"""Runner tests for batch execution helpers."""

from __future__ import annotations

import json
from hashlib import sha256
from pathlib import Path

import pytest

from evaluate_material_cli import runner
from evaluate_material_cli.criteria import MaterialType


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
    good.write_text(
        json.dumps(
            {
                "sections": {
                    "A": [
                        {
                            "criterion_id": "a_1",
                            "response": "Yes",
                            "justification": "The activity supports this criterion.",
                        }
                    ]
                }
            }
        ),
        encoding="utf-8",
    )
    assert runner.is_successful_result(good) is True


def test_evaluate_one_skips_existing(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    pdf = tmp_path / "book.pdf"
    pdf.write_text("x", encoding="utf-8")

    monkeypatch.setattr(runner, "is_successful_result", lambda _path, **_kwargs: True)

    outcome = runner.evaluate_one(
        pdf_path=pdf,
        model_name="gemini-3-flash",
        material_type="storybook",
        output_dir=tmp_path,
        verbose=False,
        overwrite=False,
    )

    assert outcome.success is True
    assert outcome.payload["status"] == "skipped"


@pytest.mark.parametrize("justification", [None, "", "   ", 7])
@pytest.mark.parametrize("context", [None, {"country_context": None, "document_context_hash": None}])
def test_saved_result_without_usable_justification_is_evaluated_again(
    justification, context, tmp_path: Path
) -> None:
    report_path = tmp_path / "report.json"
    report_path.write_text(
        json.dumps(
            {
                "sections": {
                    "Objectives": [
                        {
                            "criterion_id": "objectives_1",
                            "response": "Yes",
                            "justification": justification,
                        }
                    ]
                },
                "scores": {"final_score": 100.0},
                "failed_sections": [],
                "country_context": None,
                "document_context_hash": None,
            }
        ),
        encoding="utf-8",
    )

    assert runner.is_successful_result(report_path, context=context) is False


@pytest.mark.parametrize(
    ("material_type", "country_context", "expected_country"),
    [
        ("lesson_plan_literacy_handwriting", " Kenya ", "Kenya"),
        ("lesson_plan_literacy_handwriting", "  ", None),
        ("storybook_decodable", "Kenya", None),
    ],
)
def test_modern_batch_result_reuse_checks_effective_context(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    material_type: MaterialType,
    country_context: str,
    expected_country: str | None,
) -> None:
    pdf = tmp_path / "book.pdf"
    pdf.write_bytes(b"%PDF-1.4\n%stub")
    out_dir = tmp_path / "out"
    calls: list[tuple[str | None, str | None]] = []

    def fake_eval_resource(**kwargs):
        calls.append((kwargs["country_context"], kwargs["document_context"]))
        return {
            "pdf_path": str(pdf),
            "model": "model",
            "sections": {
                "Objectives": [
                    {
                        "criterion_id": "objectives_1",
                        "response": "Yes",
                        "justification": "The lesson states a measurable objective.",
                    }
                ]
            },
            "failed_sections": [],
        }

    monkeypatch.setattr(runner, "evaluate_resource", fake_eval_resource)

    def run(country: str | None, document: str | None, *, overwrite: bool = False):
        return runner.evaluate_batch(
            input_dir=tmp_path,
            models=["model"],
            material_type=material_type,
            output_dir=out_dir,
            glob_pattern="*.pdf",
            verbose=False,
            overwrite=overwrite,
            country_context=country,
            document_context=document,
        )["model"]

    document = " Teacher guide.\n"
    assert run(country_context, document)["success"] == 1
    assert calls == [(expected_country, document)]
    result_path = runner.output_path_for(pdf, "model", material_type, out_dir)
    result = json.loads(result_path.read_text(encoding="utf-8"))
    assert result["country_context"] == expected_country
    assert result["document_context_hash"] == sha256(document.encode("utf-8")).hexdigest()
    assert run(expected_country, document)["skipped"] == 1
    assert len(calls) == 1

    document = document.strip()
    assert run(country_context, document)["success"] == 1
    assert calls[-1] == (expected_country, document)
    assert len(calls) == 2

    if material_type == "storybook_decodable":
        assert run("Tanzania", document)["skipped"] == 1
    else:
        assert run("Tanzania", document)["success"] == 1
        assert calls[-1] == ("Tanzania", document)

    for field in ("country_context", "document_context_hash", "failed_sections", "scores"):
        result = json.loads(result_path.read_text(encoding="utf-8"))
        del result[field]
        result_path.write_text(json.dumps(result), encoding="utf-8")
        assert run("Tanzania", document)["success"] == 1

    result = json.loads(result_path.read_text(encoding="utf-8"))
    result["failed_sections"] = ["Objectives"]
    result_path.write_text(json.dumps(result), encoding="utf-8")
    assert run("Tanzania", document)["success"] == 1
    assert run("Tanzania", document, overwrite=True)["success"] == 1


def test_evaluate_one_success_writes_file(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    pdf = tmp_path / "book.pdf"
    pdf.write_text("x", encoding="utf-8")

    monkeypatch.setattr(runner, "is_successful_result", lambda _path: False)
    monkeypatch.setattr(runner, "_validate_pdf_pages_for_model", lambda *_: None)

    def fake_eval_resource(**_kwargs):
        return {
            "pdf_path": str(pdf),
            "model": "gemini-3-flash",
            "sections": {
                "Topical Interest and Story Structure": [{"criterion_id": "topical_1", "response": "Yes"}]
            },
        }

    monkeypatch.setattr(runner, "evaluate_resource", fake_eval_resource)
    monkeypatch.setattr(runner, "calculate_scores_from_results", lambda *_: object())
    monkeypatch.setattr(runner, "scores_to_dict", lambda *_: {"final_score": 99.0})

    outcome = runner.evaluate_one(
        pdf_path=pdf,
        model_name="gemini-3-flash",
        material_type="storybook",
        output_dir=tmp_path,
        verbose=False,
        overwrite=True,
    )

    assert outcome.success is True
    assert outcome.payload["material_type"] == "storybook"
    assert outcome.output_path.name == "book_storybook_gemini-3-flash.json"
    assert outcome.payload["scores"]["final_score"] == 99.0
    criterion = outcome.payload["sections"]["Topical Interest and Story Structure"][0]
    assert criterion["question"]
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
        material_type="textbook",
        output_dir=tmp_path,
        verbose=False,
        overwrite=True,
    )

    assert outcome.success is False
    assert outcome.payload["error_type"] == "RuntimeError"


def test_evaluate_one_validation_failure_writes_error(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    pdf = tmp_path / "book.pdf"
    pdf.write_text("x", encoding="utf-8")

    def fail_validation(*_args, **_kwargs):
        raise ValueError("too many pages")

    monkeypatch.setattr(runner, "is_successful_result", lambda _path: False)
    monkeypatch.setattr(runner, "_validate_pdf_pages_for_model", fail_validation)

    outcome = runner.evaluate_one(
        pdf_path=pdf,
        model_name="gemini-3-flash",
        material_type="storybook",
        output_dir=tmp_path,
        verbose=False,
        overwrite=True,
    )

    assert outcome.success is False
    assert outcome.payload["error_type"] == "ValueError"
    assert outcome.payload["error"] == "too many pages"
    assert outcome.output_path.exists()


def test_evaluate_batch_and_stats(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    input_dir = tmp_path / "in"
    input_dir.mkdir()
    (input_dir / "a.pdf").write_text("x", encoding="utf-8")
    (input_dir / "b.pdf").write_text("x", encoding="utf-8")

    calls: list[tuple[str, str]] = []

    def fake_evaluate_one(**kwargs):
        pdf_name = Path(kwargs["pdf_path"]).name
        model = kwargs["model_name"]
        calls.append((pdf_name, model))
        if pdf_name == "a.pdf" and model == "m1":
            return runner.EvaluationOutcome(True, tmp_path / "x.json", {"status": "skipped"})
        if model == "m2":
            return runner.EvaluationOutcome(False, tmp_path / "x.json", {"error_type": "ValueError"})
        return runner.EvaluationOutcome(True, tmp_path / "x.json", {"sections": {}})

    monkeypatch.setattr(runner, "evaluate_one", fake_evaluate_one)

    stats = runner.evaluate_batch(
        input_dir=input_dir,
        models=["m1", "m2"],
        material_type="storybook",
        output_dir=tmp_path / "out",
        glob_pattern="*.pdf",
        verbose=False,
        overwrite=False,
    )

    assert len(calls) == 4
    assert stats["m1"] == {"success": 1, "failed": 0, "skipped": 1}
    assert stats["m2"] == {"success": 0, "failed": 2, "skipped": 0}


def test_evaluate_batch_continues_after_validation_failure(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    input_dir = tmp_path / "in"
    output_dir = tmp_path / "out"
    input_dir.mkdir()
    (input_dir / "a.pdf").write_text("x", encoding="utf-8")
    (input_dir / "b.pdf").write_text("x", encoding="utf-8")

    def fake_validate(pdf_path: Path, model_name: str) -> None:
        if pdf_path.name == "a.pdf" and model_name == "m1":
            raise ValueError("too many pages")

    def fake_evaluate_resource(**kwargs):
        return {"pdf_path": str(kwargs["pdf_path"]), "model": kwargs["model_name"], "sections": {"A": []}}

    monkeypatch.setattr(runner, "is_successful_result", lambda _path: False)
    monkeypatch.setattr(runner, "_validate_pdf_pages_for_model", fake_validate)
    monkeypatch.setattr(runner, "evaluate_resource", fake_evaluate_resource)
    monkeypatch.setattr(runner, "calculate_scores_from_results", lambda *_: object())
    monkeypatch.setattr(runner, "scores_to_dict", lambda *_: {"final_score": 99.0})

    stats = runner.evaluate_batch(
        input_dir=input_dir,
        models=["m1"],
        material_type="storybook",
        output_dir=output_dir,
        glob_pattern="*.pdf",
        verbose=False,
        overwrite=True,
    )

    assert stats["m1"] == {"success": 1, "failed": 1, "skipped": 0}

    failure_output = runner.output_path_for(input_dir / "a.pdf", "m1", "storybook", output_dir)
    success_output = runner.output_path_for(input_dir / "b.pdf", "m1", "storybook", output_dir)

    assert json.loads(failure_output.read_text(encoding="utf-8"))["error_type"] == "ValueError"
    assert json.loads(success_output.read_text(encoding="utf-8"))["scores"]["final_score"] == 99.0


def test_evaluate_batch_handles_unexpected_evaluate_one_exception(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    input_dir = tmp_path / "in"
    output_dir = tmp_path / "out"
    input_dir.mkdir()
    (input_dir / "a.pdf").write_text("x", encoding="utf-8")
    (input_dir / "b.pdf").write_text("x", encoding="utf-8")

    def fake_evaluate_one(**kwargs):
        if Path(kwargs["pdf_path"]).name == "a.pdf":
            raise RuntimeError("unexpected")
        return runner.EvaluationOutcome(True, output_dir / "b_m1.json", {"sections": {}})

    monkeypatch.setattr(runner, "evaluate_one", fake_evaluate_one)

    stats = runner.evaluate_batch(
        input_dir=input_dir,
        models=["m1"],
        material_type="storybook",
        output_dir=output_dir,
        glob_pattern="*.pdf",
        verbose=False,
        overwrite=False,
    )

    assert stats["m1"] == {"success": 1, "failed": 1, "skipped": 0}
    failure_output = runner.output_path_for(input_dir / "a.pdf", "m1", "storybook", output_dir)
    assert json.loads(failure_output.read_text(encoding="utf-8"))["error_type"] == "RuntimeError"


def test_evaluate_batch_no_files(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        runner.evaluate_batch(
            input_dir=tmp_path,
            models=["m1"],
            material_type="storybook",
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
