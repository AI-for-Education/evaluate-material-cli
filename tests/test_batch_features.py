"""Acceptance tests for the synchronized local batch contract."""

from __future__ import annotations

import csv
import json
from pathlib import Path

import pytest

from evaluate_material_cli import runner


def _mock_success(monkeypatch: pytest.MonkeyPatch, *, failed_sections: list[str] | None = None) -> None:
    monkeypatch.setattr(runner, "_validate_pdf_pages_for_model", lambda *_args: None)
    monkeypatch.setattr(
        runner,
        "evaluate_resource",
        lambda **_kwargs: {
            "sections": {"A": [{"response": "Yes"}]},
            "failed_sections": failed_sections or [],
        },
    )
    monkeypatch.setattr(runner, "calculate_scores_from_results", lambda *_args: object())
    monkeypatch.setattr(runner, "scores_to_dict", lambda *_args: {"final_score": 100.0})
    monkeypatch.setattr(runner, "_score_report", lambda **kwargs: f"STATUS: {kwargs['status']}\n")


def test_registry_is_complete_consistent_and_has_one_default_per_family() -> None:
    assert set(runner.MATERIAL_REGISTRY) == set(runner.MATERIAL_CONFIGS)
    assert set(runner.MATERIAL_REGISTRY) == set(runner.CRITERIA_LOADERS)
    assert len(runner.MATERIAL_REGISTRY) == 17
    families = {spec.family for spec in runner.MATERIAL_REGISTRY.values()}
    assert families == {"storybook", "textbook", "lesson_plan"}
    for family in families:
        defaults = sum(
            spec.family == family and spec.family_default for spec in runner.MATERIAL_REGISTRY.values()
        )
        assert defaults == 1
    assert runner.MATERIAL_REGISTRY["storybook_picture_child"].consumes_country_context is True
    assert runner.MATERIAL_REGISTRY["storybook"].consumes_country_context is False


def test_material_alias_resolution_and_conflicts() -> None:
    assert runner.resolve_material_type("storybook", None) == "storybook"
    assert runner.resolve_material_type(None, "textbook") == "textbook"
    assert runner.resolve_material_type(" storybook ", "storybook") == "storybook"
    with pytest.raises(ValueError, match="Conflicting"):
        runner.resolve_material_type("storybook", "textbook")
    with pytest.raises(ValueError, match="Unknown"):
        runner.resolve_material_type("unknown", None)


@pytest.mark.parametrize("value", ["../bad", "CON", "bad/name", "x" * 65, ".", "name."])
def test_family_components_reject_cross_platform_unsafe_values(value: str) -> None:
    with pytest.raises(ValueError, match="Unsafe"):
        runner._validate_component(value, "family")


def test_labels_trim_and_reject_controls_or_overlength() -> None:
    assert runner._validate_label("  useful  ", "label") == "useful"
    assert runner._validate_label("  ", "label") is None
    with pytest.raises(ValueError):
        runner._validate_label("bad\nlabel", "label")
    with pytest.raises(ValueError):
        runner._validate_label("x" * 121, "label")


def test_folder_dry_run_is_deterministic_and_writes_nothing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    input_dir = tmp_path / "input"
    input_dir.mkdir()
    (input_dir / "b.pdf").write_bytes(b"b")
    (input_dir / "a.pdf").write_bytes(b"a")
    output = tmp_path / "output"

    result = runner.evaluate_batch(
        input_dir=input_dir,
        models=["gemini-3-flash", "claude-sonnet-4-6"],
        material_type="storybook",
        output_dir=output,
        dry_run=True,
        verbose=False,
    )

    assert result.exit_code == 0
    assert not output.exists()
    lines = [json.loads(line) for line in capsys.readouterr().out.splitlines() if line.startswith("{")]
    assert [(line["order"], Path(line["source_pdf"]).name, line["model"]) for line in lines] == [
        (1, "a.pdf", "gemini-3-flash"),
        (2, "a.pdf", "claude-sonnet-4-6"),
        (3, "b.pdf", "gemini-3-flash"),
        (4, "b.pdf", "claude-sonnet-4-6"),
    ]
    assert {line["action"] for line in lines} == {"run"}


def test_manifest_bom_disabled_rows_labels_and_relative_paths(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    pdf = tmp_path / "book.pdf"
    pdf.write_bytes(b"book")
    manifest = tmp_path / "manifest.csv"
    manifest.write_text(
        "\ufeffenabled,pdf_path,category,material_type,model,country_context,document_context,output_label\n"
        "false,,,,,,,\n"
        "true,book.pdf,storybook,storybook_picture_child,gemini-3-flash, Kenya , Notes , Label \n",
        encoding="utf-8",
    )

    runner.evaluate_batch(manifest_csv=manifest, dry_run=True, verbose=False)

    output = capsys.readouterr().out
    assert "Disabled manifest row: 2" in output
    item = next(json.loads(line) for line in output.splitlines() if line.startswith("{"))
    assert item["source_pdf"] == str(pdf.resolve())
    assert item["country_context"] == "Kenya"
    assert item["document_context"] == "Notes"
    assert item["output_label"] == "Label"


@pytest.mark.parametrize(
    "header,value,match",
    [
        ("enabled,pdf_path,material_type,model,extra", "true,x.pdf,storybook,m,x", "Unknown"),
        ("enabled,pdf_path,material_type,model", "maybe,x.pdf,storybook,m", "enabled"),
        ("enabled,pdf_path,pdf_path,material_type,model", "true,x.pdf,x.pdf,storybook,m", "duplicate"),
    ],
)
def test_manifest_schema_is_strict(tmp_path: Path, header: str, value: str, match: str) -> None:
    manifest = tmp_path / "manifest.csv"
    manifest.write_text(f"{header}\n{value}\n", encoding="utf-8")
    with pytest.raises(ValueError, match=match):
        runner.evaluate_batch(manifest_csv=manifest, dry_run=True)


def test_manifest_rejects_batch_wide_overrides(tmp_path: Path) -> None:
    pdf = tmp_path / "book.pdf"
    pdf.write_bytes(b"book")
    manifest = tmp_path / "manifest.csv"
    manifest.write_text(
        "pdf_path,material_type,model\nbook.pdf,storybook,gemini-3-flash\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="rejects"):
        runner.evaluate_batch(manifest_csv=manifest, models=["gemini-3-flash"], dry_run=True)


def test_organized_folders_are_recursive_ordered_and_registry_driven(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = tmp_path / "organized"
    nested = root / "lesson_plan" / "nested"
    nested.mkdir(parents=True)
    (nested / "b.pdf").write_bytes(b"b")
    story = root / "storybook"
    story.mkdir()
    (story / "a.pdf").write_bytes(b"a")

    runner.evaluate_batch(
        input_dir=root,
        models=["gemini-3-flash"],
        organized_folders=True,
        family_defaults={"lesson_plan": "lesson_plan_numeracy"},
        dry_run=True,
    )

    items = [json.loads(line) for line in capsys.readouterr().out.splitlines() if line.startswith("{")]
    assert [item["family"] for item in items] == ["lesson_plan", "storybook"]
    assert items[0]["material_type"] == "lesson_plan_numeracy"


def test_unknown_organized_family_fails_before_output_creation(tmp_path: Path) -> None:
    root = tmp_path / "organized"
    unknown = root / "unknown"
    unknown.mkdir(parents=True)
    (unknown / "x.pdf").write_bytes(b"x")
    output = tmp_path / "out"
    with pytest.raises(ValueError, match="Unknown material family"):
        runner.evaluate_batch(
            input_dir=root,
            models=["gemini-3-flash"],
            organized_folders=True,
            output_dir=output,
        )
    assert not output.exists()


@pytest.mark.parametrize("failed_sections,expected", [([], "success"), (["A"], "incomplete")])
def test_single_result_identity_reports_and_status(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    failed_sections: list[str],
    expected: str,
) -> None:
    _mock_success(monkeypatch, failed_sections=failed_sections)
    pdf = tmp_path / "same name.pdf"
    pdf.write_bytes(b"pdf")
    output = tmp_path / "output"

    outcome = runner.evaluate_one(
        pdf_path=pdf,
        model_name="gemini-3-flash",
        material_type="storybook",
        output_dir=output,
        verbose=False,
        overwrite=False,
        country_context=" Kenya ",
        document_context=" Notes ",
    )

    assert outcome.payload["status"] == expected
    assert outcome.success is (expected == "success")
    assert outcome.output_path.name.endswith("_result.json")
    assert outcome.report_path is not None and outcome.report_path.is_file()
    assert outcome.payload["identity"]["country_context_hash"] is None
    assert outcome.payload["supplied_country_context"] == "Kenya"
    assert "Kenya" not in json.dumps(outcome.payload["identity"])


def test_single_exact_success_skips_and_incomplete_reruns(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _mock_success(monkeypatch)
    pdf = tmp_path / "book.pdf"
    pdf.write_bytes(b"pdf")
    first = runner.evaluate_one(
        pdf_path=pdf,
        model_name="gemini-3-flash",
        material_type="storybook",
        output_dir=tmp_path / "out",
        verbose=False,
        overwrite=False,
    )
    second = runner.evaluate_one(
        pdf_path=pdf,
        model_name="gemini-3-flash",
        material_type="storybook",
        output_dir=tmp_path / "out",
        verbose=False,
        overwrite=False,
    )
    assert first.payload["status"] == "success"
    assert second.payload["status"] == "skipped"


def test_batch_writes_exact_summaries_metadata_log_and_continues(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    input_dir = tmp_path / "input"
    input_dir.mkdir()
    (input_dir / "a.pdf").write_bytes(b"a")
    (input_dir / "b.pdf").write_bytes(b"b")
    _mock_success(monkeypatch)
    calls = {"value": 0}

    def evaluate(**_kwargs):
        calls["value"] += 1
        if calls["value"] == 1:
            raise RuntimeError("first fails")
        return {"sections": {"A": [{"response": "Yes"}]}, "failed_sections": []}

    monkeypatch.setattr(runner, "evaluate_resource", evaluate)
    result = runner.evaluate_batch(
        input_dir=input_dir,
        models=["gemini-3-flash"],
        material_type="storybook",
        output_dir=tmp_path / "out",
        verbose=False,
    )

    assert result.exit_code == 1
    assert calls["value"] == 2
    assert result.run_root is not None
    rows = json.loads((result.run_root / "batch_summary.json").read_text(encoding="utf-8"))
    assert tuple(rows[0]) == runner.SUMMARY_FIELDS
    assert [row["status"] for row in rows] == ["failed", "success"]
    with (result.run_root / "batch_summary.csv").open(encoding="utf-8", newline="") as handle:
        assert tuple(next(csv.reader(handle))) == runner.SUMMARY_FIELDS
    metadata = json.loads((result.run_root / "run_metadata.json").read_text(encoding="utf-8"))
    assert metadata["api_target_sha"] == runner.API_TARGET_SHA
    log_lines = (result.run_root / "process_log.jsonl").read_text().splitlines()
    events = [json.loads(line)["event"] for line in log_lines]
    required = {
        "run_started",
        "item_started",
        "item_failed",
        "item_finished",
        "summary_written",
        "run_finished",
    }
    assert required <= set(events)


def test_resume_skips_only_exact_complete_success_and_overwrite_reruns(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    input_dir = tmp_path / "input"
    input_dir.mkdir()
    (input_dir / "book.pdf").write_bytes(b"book")
    _mock_success(monkeypatch)
    first = runner.evaluate_batch(
        input_dir=input_dir,
        models=["gemini-3-flash"],
        material_type="storybook",
        output_dir=tmp_path / "out",
        verbose=False,
    )
    assert first.run_root is not None

    runner.evaluate_batch(
        input_dir=input_dir,
        models=["gemini-3-flash"],
        material_type="storybook",
        resume_run=first.run_root,
        dry_run=True,
        verbose=False,
    )
    item = next(json.loads(line) for line in capsys.readouterr().out.splitlines() if line.startswith("{"))
    assert item["action"] == "skip"

    skipped = runner.evaluate_batch(
        input_dir=input_dir,
        models=["gemini-3-flash"],
        material_type="storybook",
        resume_run=first.run_root,
        verbose=False,
    )
    assert skipped["gemini-3-flash"]["skipped"] == 1

    rerun = runner.evaluate_batch(
        input_dir=input_dir,
        models=["gemini-3-flash"],
        material_type="storybook",
        resume_run=first.run_root,
        overwrite=True,
        verbose=False,
    )
    assert rerun.run_root == first.run_root
    assert rerun["gemini-3-flash"]["success"] == 1


def test_batch_overwrite_requires_resume(tmp_path: Path) -> None:
    input_dir = tmp_path / "input"
    input_dir.mkdir()
    (input_dir / "book.pdf").write_bytes(b"book")
    with pytest.raises(ValueError, match="resume_run"):
        runner.evaluate_batch(
            input_dir=input_dir,
            models=["gemini-3-flash"],
            material_type="storybook",
            output_dir=tmp_path / "out",
            overwrite=True,
        )


def test_model_configuration_is_strict_and_secret_fields_are_removed(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    supported = tmp_path / "supported.yaml"
    supported.write_text("model:\n  max_pages: 1\n", encoding="utf-8")
    custom = tmp_path / "custom.yaml"
    custom.write_text(
        "Provider:\n"
        "  Api_Key: do-not-store\n"
        "  values:\n"
        "    - safe\n"
        "  models:\n"
        "    model:\n"
        "      Token_Limit_Completion: 10\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(runner, "SUPPORTED_MODELS_PATH", supported)
    monkeypatch.setattr(runner, "CUSTOM_MODELS_PATH", custom)
    resolved = runner._resolved_model_configuration("model")
    assert "Api_Key" not in resolved["provider_config"]
    assert resolved["provider_config"]["values"] == ["safe"]
    with pytest.raises(ValueError, match="Unsupported"):
        runner._resolved_model_configuration("missing")


def test_model_without_custom_configuration_is_rejected(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    supported = tmp_path / "supported.yaml"
    supported.write_text("model:\n  max_pages: 1\n", encoding="utf-8")
    custom = tmp_path / "custom.yaml"
    custom.write_text("Provider: not-a-mapping\n", encoding="utf-8")
    monkeypatch.setattr(runner, "SUPPORTED_MODELS_PATH", supported)
    monkeypatch.setattr(runner, "CUSTOM_MODELS_PATH", custom)
    with pytest.raises(ValueError, match="no custom"):
        runner._resolved_model_configuration("model")


def test_manifest_empty_wrong_width_and_missing_required_fields(tmp_path: Path) -> None:
    manifest = tmp_path / "manifest.csv"
    manifest.write_text("", encoding="utf-8")
    with pytest.raises(ValueError, match="empty"):
        runner._parse_manifest(manifest)
    manifest.write_text("pdf_path,material_type,model\nx.pdf,storybook\n", encoding="utf-8")
    with pytest.raises(ValueError, match="wrong number"):
        runner._parse_manifest(manifest)
    manifest.write_text("pdf_path,material_type,model\n,storybook,model\n", encoding="utf-8")
    with pytest.raises(ValueError, match="requires pdf_path"):
        runner._parse_manifest(manifest)


def test_duplicate_content_identity_is_rejected(tmp_path: Path) -> None:
    first = tmp_path / "a.pdf"
    second = tmp_path / "b.pdf"
    first.write_bytes(b"same")
    second.write_bytes(b"same")
    items = [
        runner.BatchItem(1, first, "storybook", "gemini-3-flash", "a.pdf"),
        runner.BatchItem(2, second, "storybook", "gemini-3-flash", "b.pdf"),
    ]
    with pytest.raises(ValueError, match="Duplicate"):
        runner._assign_identities(items)


def test_candidate_and_atomic_reservation_use_smallest_collision_suffix(tmp_path: Path) -> None:
    timestamp = runner.datetime(2026, 7, 15, tzinfo=runner.UTC)
    first = runner._candidate_run_root(tmp_path, timestamp)
    first.mkdir()
    second = Path(f"{first}-1")
    second.mkdir()
    assert runner._candidate_run_root(tmp_path, timestamp) == Path(f"{first}-2")

    candidate = tmp_path / "reserved"
    candidate.mkdir()
    assert runner._reserve_run_root(candidate) == Path(f"{candidate}-1").resolve()


def test_complete_result_rejects_invalid_json(tmp_path: Path) -> None:
    result = tmp_path / "result.json"
    report = tmp_path / "report.txt"
    report.write_text("report", encoding="utf-8")
    result.write_text("not json", encoding="utf-8")
    assert runner._complete_result(result, {}, report) is False


def test_resume_metadata_mismatch_and_missing_root_are_rejected(tmp_path: Path) -> None:
    item = runner.BatchItem(1, tmp_path / "book.pdf", "storybook", "gemini-3-flash", "book.pdf")
    with pytest.raises(ValueError, match="existing"):
        runner._load_resume(tmp_path / "missing", [item], "digest", False)
    root = tmp_path / "run"
    root.mkdir()
    (root / "run_metadata.json").write_text("{}", encoding="utf-8")
    with pytest.raises(ValueError, match="mismatch"):
        runner._load_resume(root, [item], "digest", False)
