"""Parity tests for legacy material behavior in evaluation-api's Evaluate pathway."""

from evaluate_material_cli.base_scorer import MATERIAL_CONFIGS, build_section_prompt
from evaluate_material_cli.criteria import CRITERIA_LOADERS, load_criteria
from evaluate_material_cli.score_calculator import calculate_scores_from_results


def _criterion_count(sections) -> int:
    return sum(len(section.criteria) for section in sections.values())


def test_legacy_rubric_composition_matches_evaluation_api() -> None:
    storybook = load_criteria("storybook")
    textbook = load_criteria("textbook")
    lesson_plan = load_criteria("lesson_plan")

    assert (len(storybook), _criterion_count(storybook)) == (7, 54)
    assert (len(textbook), _criterion_count(textbook)) == (11, 64)
    assert (len(lesson_plan), _criterion_count(lesson_plan)) == (11, 58)

    assert storybook["Bias"].criteria[0].question.startswith("Is the book free from bias?")
    assert textbook["Bias"].criteria[0].question == "Is the resource biased?"
    assert lesson_plan["Bias"].criteria[0].question.startswith("Is the resource free from bias?")


def test_registered_material_types_match_api_and_load_the_same_criteria_for_scoring() -> None:
    assert (
        set(MATERIAL_CONFIGS)
        == set(CRITERIA_LOADERS)
        == {
            "storybook",
            "storybook_decodable",
            "storybook_picture_child",
            "storybook_picture_adult",
            "storybook_informational_child",
            "storybook_informational_adult",
            "textbook",
            "textbook_numeracy_independent_use",
            "textbook_numeracy_teacher_mediated",
            "textbook_literacy_independent_use",
            "textbook_literacy_teacher_mediated",
            "lesson_plan",
            "lesson_plan_numeracy",
            "lesson_plan_literacy_phonics",
            "lesson_plan_literacy_vocabulary",
            "lesson_plan_literacy_grammar",
            "lesson_plan_literacy_writing",
            "lesson_plan_literacy_reading_comprehension",
            "lesson_plan_literacy_handwriting",
        }
    )
    for material_type, config in MATERIAL_CONFIGS.items():
        assert config["resource_type"] == material_type
        assert config["criteria_loader"]() == CRITERIA_LOADERS[material_type]()


def test_legacy_gating_remains_rubric_driven() -> None:
    assert load_criteria("storybook")["Cultural Relevancy"].gating_question
    assert load_criteria("textbook")["Topical Relevancy"].gating_question
    assert load_criteria("lesson_plan")["Cultural Relevance and Representation"].gating_question


def test_factual_prompts_follow_each_legacy_rubric_polarity() -> None:
    storybook_factual = load_criteria("storybook")["Factual Accuracy"]
    textbook_factual = load_criteria("textbook")["Factual Accuracy"]
    lesson_plan_factual = load_criteria("lesson_plan")["Factual Accuracy"]

    storybook_prompt = build_section_prompt(
        "Factual Accuracy",
        storybook_factual.criteria,
        resource_type="storybook",
        requires_justification=True,
        requires_severity=storybook_factual.requires_severity,
    )
    textbook_prompt = build_section_prompt(
        "Factual Accuracy",
        textbook_factual.criteria,
        resource_type="textbook",
        requires_justification=True,
        requires_severity=textbook_factual.requires_severity,
    )
    lesson_plan_prompt = build_section_prompt(
        "Factual Accuracy",
        lesson_plan_factual.criteria,
        resource_type="lesson_plan",
        requires_justification=True,
        requires_severity=lesson_plan_factual.requires_severity,
    )

    assert '- If "No", specify whether this is a "Minor" or "Major" issue' in storybook_prompt
    assert '- If "Yes", specify whether this is a "Minor" or "Major" issue' in textbook_prompt
    assert '- If "No", specify whether this is a "Minor" or "Major" issue' in lesson_plan_prompt


def test_indicator_scoring_follows_each_legacy_rubric_polarity() -> None:
    no_response = {
        "pdf_path": "material.pdf",
        "model": "test-model",
        "sections": {
            "Bias": [
                {
                    "criterion_id": "bias_1",
                    "response": "No",
                    "justification": "Issue",
                    "severity": "Major",
                }
            ]
        },
    }
    yes_response = {
        **no_response,
        "sections": {
            "Bias": [
                {
                    "criterion_id": "bias_1",
                    "response": "Yes",
                    "justification": "Issue",
                    "severity": "Major",
                }
            ]
        },
    }

    assert calculate_scores_from_results(no_response, "storybook").bias_indicator.has_issues is True
    assert calculate_scores_from_results(no_response, "lesson_plan").bias_indicator.has_issues is True
    assert calculate_scores_from_results(no_response, "textbook").bias_indicator.has_issues is False
    assert calculate_scores_from_results(yes_response, "textbook").bias_indicator.has_issues is True
