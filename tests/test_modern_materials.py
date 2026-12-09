from pathlib import Path
from unittest.mock import Mock

import pytest

from evaluate_material_cli import base_scorer
from evaluate_material_cli.criteria import CRITERIA_LOADERS, SELECTED_COUNTRY_CONTEXT_TYPES

COUNTRY_SECTIONS = {
    "storybook_picture_child": "Cultural Relevancy",
    "storybook_picture_adult": "Cultural Relevancy",
    "storybook_informational_child": "Cultural Relevancy",
    "storybook_informational_adult": "Cultural Relevancy",
    "textbook_numeracy_independent_use": "Topical Relevancy",
    "textbook_numeracy_teacher_mediated": "Topical Relevancy",
    "textbook_literacy_independent_use": "Topical Relevancy",
    "textbook_literacy_teacher_mediated": "Topical Relevancy",
    "lesson_plan_numeracy": "Cultural Relevance and Representation",
    "lesson_plan_literacy_phonics": "Cultural Relevance and Representation",
    "lesson_plan_literacy_vocabulary": "Cultural Relevance and Representation",
    "lesson_plan_literacy_grammar": "Cultural Relevance and Representation",
    "lesson_plan_literacy_writing": "Cultural Relevance and Representation",
    "lesson_plan_literacy_reading_comprehension": "Cultural Relevance and Representation",
    "lesson_plan_literacy_handwriting": "Cultural Relevance and Representation",
}


@pytest.fixture
def mocked_section_calls(monkeypatch):
    monkeypatch.setattr(base_scorer, "get_caller", Mock(return_value=object()))

    def section_answers(caller, pdf_path, section_name, criteria, **kwargs):
        return [
            base_scorer.CriterionResult(
                criterion_id=criterion.id, response="Yes", justification="Synthetic criterion evidence"
            )
            for criterion in criteria
        ]

    section_eval = Mock(side_effect=section_answers)
    monkeypatch.setattr(base_scorer, "evaluate_section_batched", section_eval)
    return section_eval


def test_material_registries_load_the_same_rubrics():
    assert SELECTED_COUNTRY_CONTEXT_TYPES == set(COUNTRY_SECTIONS)


@pytest.mark.parametrize("material", COUNTRY_SECTIONS)
@pytest.mark.parametrize("country", ["   ", "  Kenya  "])
def test_modern_evaluation_applies_selected_country(material, country, mocked_section_calls):
    result = base_scorer.evaluate_resource(
        "lesson.pdf",
        verbose=False,
        country_context=country,
        document_context="Grade 1 teacher guide",
        **base_scorer.MATERIAL_CONFIGS[material],
    )
    country_section = COUNTRY_SECTIONS[material]
    calls = {call.args[2]: call for call in mocked_section_calls.call_args_list}
    assert result["failed_sections"] == []
    assert result["gating"] == {}
    if country.strip():
        assert result["country_context"] == "Kenya"
        assert country_section in calls
        assert all(
            call.kwargs["document_context"] == "Selected country context: Kenya\n\nGrade 1 teacher guide"
            for call in calls.values()
        )
    else:
        assert result["country_context"] is None
        assert country_section not in calls
        assert {item["response"] for item in result["sections"][country_section]} == {"N/A"}
        assert all(call.kwargs["document_context"] == "Grade 1 teacher guide" for call in calls.values())
        if material.startswith("lesson_plan_"):
            visual_results = result["sections"]["Use of Visual Aids"]
            assert {item["criterion_id"] for item in visual_results if item["response"] == "N/A"} == {
                "visual_aids_3",
                "visual_aids_fail_2",
            }
            assert {criterion.id for criterion in calls["Use of Visual Aids"].args[3]}.isdisjoint(
                {"visual_aids_3", "visual_aids_fail_2"}
            )


def test_decodable_ignores_selected_country(mocked_section_calls):
    result = base_scorer.evaluate_resource(
        "book.pdf",
        verbose=False,
        country_context="Kenya",
        **base_scorer.MATERIAL_CONFIGS["storybook_decodable"],
    )
    assert result["country_context"] is None
    assert result["sections"]
    assert set(result["sections"]) == {call.args[2] for call in mocked_section_calls.call_args_list}
    assert all(call.kwargs["document_context"] is None for call in mocked_section_calls.call_args_list)


@pytest.mark.parametrize(
    ("material", "section_name"),
    [
        ("storybook", "Cultural Relevancy"),
        ("textbook", "Topical Relevancy"),
        ("lesson_plan", "Cultural Relevance and Representation"),
    ],
)
def test_legacy_country_gate_still_uses_pdf(material, section_name, mocked_section_calls, monkeypatch):
    gate = Mock(return_value=base_scorer.GatingQuestionResult(country_context_known="No"))
    monkeypatch.setattr(base_scorer, "evaluate_gating", gate)
    result = base_scorer.evaluate_resource(
        "legacy.pdf", verbose=False, country_context="Kenya", **base_scorer.MATERIAL_CONFIGS[material]
    )
    gate.assert_called_once()
    assert gate.call_args.args[1:3] == ("legacy.pdf", material)
    assert result["gating"][section_name]["country_context_known"] == "No"
    assert {item["response"] for item in result["sections"][section_name]} == {"N/A"}
    assert section_name not in {call.args[2] for call in mocked_section_calls.call_args_list}
    assert "country_context" not in result


@pytest.mark.parametrize(("section_name", "requires_severity"), [("Bias", False), ("Factual Accuracy", True)])
def test_modern_indicator_schema_follows_rubric(section_name, requires_severity):
    material = "lesson_plan_numeracy"
    section = CRITERIA_LOADERS[material]()[section_name]
    assert section.requires_justification
    assert section.requires_severity is requires_severity
    schema = base_scorer.create_section_response_model_with_justification(
        section_name, section.criteria, requires_severity=section.requires_severity
    ).model_json_schema()
    prompt = base_scorer.build_section_prompt(
        section_name,
        section.criteria,
        resource_type=material,
        requires_justification=section.requires_justification,
        requires_severity=section.requires_severity,
    )
    answer = next(iter(schema["$defs"].values()))
    expected_fields = {"response", "justification"}
    if requires_severity:
        expected_fields.add("severity")
    assert set(answer["properties"]) == expected_fields
    assert set(answer["required"]) == expected_fields
    assert ('If "No", specify whether this is a "Minor" or "Major" issue' in prompt) is requires_severity


def test_phonics_section_label_keeps_criterion_ids_and_lesson_prompt():
    material = "lesson_plan_literacy_phonics"
    name = "Literacy Subject-Specific Checks - Phonics Decoding"
    section = CRITERIA_LOADERS[material]()[name]
    assert section.name == name
    assert [criterion.id for criterion in section.criteria] == [
        "literacy_phonics_1",
        "literacy_phonics_2",
        "literacy_phonics_3",
        "literacy_phonics_4",
        "literacy_phonics_5",
        "literacy_phonics_6",
        "literacy_phonics_fail_1",
        "literacy_phonics_fail_2",
    ]
    prompt = base_scorer.build_section_prompt(name, section.criteria, resource_type=material)
    assert prompt.startswith(
        "You are evaluating a lesson plan for use in LMIC foundational learning classrooms."
    )
    assert (
        "Review the lesson plan PDF provided and answer ALL of the following questions "
        f'for the section "{name}".' in prompt
    )
    assert all(f"[{criterion.id}] {criterion.question}" in prompt for criterion in section.criteria)


@pytest.mark.parametrize("material", CRITERIA_LOADERS)
def test_all_section_schemas_have_provider_compatible_names_and_criterion_ids(material):
    for name, section in CRITERIA_LOADERS[material]().items():
        if section.requires_justification:
            response_model = base_scorer.create_section_response_model_with_justification(
                name, section.criteria, requires_severity=section.requires_severity
            )
        else:
            response_model = base_scorer.create_section_response_model(name, section.criteria)
        schema = response_model.model_json_schema()
        assert 1 <= len(schema["title"]) <= 64, (material, name, schema["title"])
        assert set(schema["properties"]) == {criterion.id for criterion in section.criteria}
        assert all(
            "justification" in field.annotation.model_fields for field in response_model.model_fields.values()
        )
        prompt = base_scorer.build_section_prompt(
            name,
            section.criteria,
            resource_type=material,
            requires_justification=section.requires_justification,
            requires_severity=section.requires_severity,
        )
        assert '"justification"' in prompt
        assert "Provide a brief justification for your selection" in prompt


@pytest.mark.parametrize(
    ("material", "context", "document_type"),
    [
        ("storybook", "a reading book for use in LMIC early literacy education", "reading book"),
        ("textbook", "a textbook for use in LMIC early literacy education", "textbook"),
        ("lesson_plan", "a lesson plan for use in LMIC foundational learning classrooms", "lesson plan"),
    ],
)
def test_legacy_gate_prompts_preserve_resource_wording(material, context, document_type, monkeypatch):
    document = base_scorer.LLMDocument(Data=b"%PDF-1.4\n%stub")
    document_loader = Mock(return_value=document)
    monkeypatch.setattr(base_scorer, "LLMDocument", document_loader)
    parse = Mock(return_value={"country_context_known": "Yes", "country_context": "Kenya"})
    monkeypatch.setattr(base_scorer, "_call_and_parse", parse)
    question = "Is the country context known from the publisher?"

    result = base_scorer.evaluate_gating(object(), "original.pdf", material, question)

    assert result.country_context == "Kenya"
    document_loader.assert_called_once_with(Path=Path("original.pdf"))
    message = parse.call_args.args[1][0]
    assert message.Documents == [document]
    assert message.Message.startswith(
        f"You are evaluating {context}.\n\n"
        f"Review the {document_type} PDF provided, paying attention to the {document_type} name, "
        "publisher information,\ncopyright page, and any small print."
    )
    assert f"Question: {question}" in message.Message
    assert parse.call_args.kwargs["response_schema"] is base_scorer.GatingQuestionResult


def test_invalid_section_response_is_retried_then_accepted(monkeypatch):
    """An empty justification fails schema validation and is retried instead of failing the section."""
    import json
    from types import SimpleNamespace

    monkeypatch.setattr(base_scorer.time, "sleep", lambda _: None)
    section = CRITERIA_LOADERS["lesson_plan_numeracy"]()["Bias"]
    ids = [criterion.id for criterion in section.criteria]
    invalid = {cid: {"response": "Yes", "justification": "Clear."} for cid in ids}
    invalid[ids[0]]["justification"] = "   "
    valid = {cid: {"response": "Yes", "justification": "Clear."} for cid in ids}
    caller = Mock()
    caller.call.side_effect = [
        SimpleNamespace(Message=json.dumps(invalid)),
        SimpleNamespace(Message=json.dumps(valid)),
    ]
    monkeypatch.setattr(
        base_scorer, "LLMDocument", Mock(return_value=base_scorer.LLMDocument(Data=b"%PDF-1.4\n%stub"))
    )

    results = base_scorer.evaluate_section_batched(
        caller,
        "plan.pdf",
        "Bias",
        section.criteria,
        resource_type="lesson_plan_numeracy",
        requires_justification=True,
    )

    assert caller.call.call_count == 2
    assert [r.justification for r in results] == ["Clear."] * len(ids)


def test_invalid_section_response_fails_after_retries(monkeypatch):
    import json
    from types import SimpleNamespace

    from pydantic import ValidationError

    monkeypatch.setattr(base_scorer.time, "sleep", lambda _: None)
    section = CRITERIA_LOADERS["lesson_plan_numeracy"]()["Bias"]
    caller = Mock()
    caller.call.return_value = SimpleNamespace(Message=json.dumps({}))
    monkeypatch.setattr(
        base_scorer, "LLMDocument", Mock(return_value=base_scorer.LLMDocument(Data=b"%PDF-1.4\n%stub"))
    )

    with pytest.raises(ValidationError):
        base_scorer.evaluate_section_batched(
            caller, "plan.pdf", "Bias", section.criteria, requires_justification=True
        )
    assert caller.call.call_count == 3


@pytest.mark.parametrize(
    "section_name",
    [
        "Literacy Subject-Specific Checks - Phonics Decoding Phonological Awareness",
        "Pédagogie et Évaluation des Élèves",
        "x" * 200,
        "---",
    ],
)
def test_section_response_model_name_is_valid_for_openai(section_name):
    import re

    name = base_scorer._section_response_model_name(section_name)
    assert re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", name), name
    assert name.endswith("Response")
