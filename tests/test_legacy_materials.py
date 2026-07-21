"""Parity tests for legacy material behavior in evaluation-api's Evaluate pathway."""

from evaluate_material_cli.base_scorer import MATERIAL_CONFIGS, build_section_prompt
from evaluate_material_cli.criteria import (
    load_lesson_plan_criteria,
    load_storybook_criteria,
    load_textbook_criteria,
)
from evaluate_material_cli.score_calculator import calculate_scores_from_results


def _criterion_count(sections) -> int:
    return sum(len(section.criteria) for section in sections.values())


def test_legacy_rubric_composition_matches_evaluation_api() -> None:
    storybook = load_storybook_criteria()
    textbook = load_textbook_criteria()
    lesson_plan = load_lesson_plan_criteria()

    assert (len(storybook), _criterion_count(storybook)) == (7, 54)
    assert (len(textbook), _criterion_count(textbook)) == (11, 64)
    assert (len(lesson_plan), _criterion_count(lesson_plan)) == (11, 58)

    assert storybook["Bias"].criteria[0].question.startswith("Is the book free from bias?")
    assert textbook["Bias"].criteria[0].question == "Is the resource biased?"
    assert lesson_plan["Bias"].criteria[0].question.startswith("Is the resource free from bias?")


def test_only_evaluate_pathway_legacy_material_types_are_registered() -> None:
    assert set(MATERIAL_CONFIGS) == {"storybook", "textbook", "lesson_plan"}


def test_legacy_gating_remains_rubric_driven() -> None:
    assert load_storybook_criteria()["Cultural Relevancy"].gating_question
    assert load_textbook_criteria()["Topical Relevancy"].gating_question
    assert load_lesson_plan_criteria()["Cultural Relevance and Representation"].gating_question


def test_indicator_prompts_follow_each_legacy_rubric_polarity() -> None:
    storybook_bias = load_storybook_criteria()["Bias"]
    textbook_bias = load_textbook_criteria()["Bias"]
    lesson_plan_bias = load_lesson_plan_criteria()["Bias"]

    storybook_prompt = build_section_prompt(
        "Bias",
        storybook_bias.criteria,
        resource_type="storybook",
        requires_justification=True,
    )
    textbook_prompt = build_section_prompt(
        "Bias",
        textbook_bias.criteria,
        resource_type="textbook",
        requires_justification=True,
    )
    lesson_plan_prompt = build_section_prompt(
        "Bias",
        lesson_plan_bias.criteria,
        resource_type="lesson_plan",
        requires_justification=True,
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
