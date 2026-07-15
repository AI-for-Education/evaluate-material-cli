"""Tests for the score_calculator module."""

import json

import pytest

from evaluate_material_cli.criteria import (
    CriterionType,
    load_lesson_plan_criteria,
    load_storybook_criteria,
    load_storybook_decodable_criteria,
    load_storybook_picture_adult_criteria,
    load_storybook_picture_child_criteria,
)
from evaluate_material_cli.score_calculator import (
    CRITERIA_LOADERS,
    BiasFactualIndicator,
    EvaluationScores,
    SectionScore,
    SuitabilityRating,
    _build_criterion_type_lookup,
    batch_calculate_scores,
    calculate_scores_from_results,
    calculate_section_score,
    extract_bias_factual_indicator,
    format_scores_report,
    get_suitability_rating,
    load_and_calculate_scores,
    scores_to_dict,
)


class TestGetSuitabilityRating:
    """Tests for get_suitability_rating function."""

    def test_high_quality_at_80(self):
        assert get_suitability_rating(80) == SuitabilityRating.HIGH_QUALITY

    def test_high_quality_at_100(self):
        assert get_suitability_rating(100) == SuitabilityRating.HIGH_QUALITY

    def test_moderate_quality_at_79(self):
        assert get_suitability_rating(79) == SuitabilityRating.MODERATE_QUALITY

    def test_moderate_quality_at_50(self):
        assert get_suitability_rating(50) == SuitabilityRating.MODERATE_QUALITY

    def test_low_fitness_at_49(self):
        assert get_suitability_rating(49) == SuitabilityRating.LOW_CONTEXTUAL_FITNESS

    def test_low_fitness_at_0(self):
        assert get_suitability_rating(0) == SuitabilityRating.LOW_CONTEXTUAL_FITNESS


class TestBuildCriterionTypeLookup:
    """Tests for _build_criterion_type_lookup function."""

    def test_builds_lookup_with_all_criteria(self):
        lookup = _build_criterion_type_lookup(load_storybook_criteria)
        # Check a known positive criterion
        assert "topical_1" in lookup
        assert lookup["topical_1"][0] == "Topical Interest and Story Structure"
        assert lookup["topical_1"][1] == CriterionType.POSITIVE

    def test_includes_fail_conditions(self):
        lookup = _build_criterion_type_lookup(load_storybook_criteria)
        assert "topical_fail_1" in lookup
        assert lookup["topical_fail_1"][1] == CriterionType.FAIL_CONDITION

    def test_storybook_variant_loaders_are_registered(self):
        assert CRITERIA_LOADERS["storybook_decodable"] is load_storybook_decodable_criteria
        assert CRITERIA_LOADERS["storybook_picture_child"] is load_storybook_picture_child_criteria
        assert CRITERIA_LOADERS["storybook_picture_adult"] is load_storybook_picture_adult_criteria

    @pytest.mark.parametrize(
        ("resource_type", "expected_section_count"),
        [
            ("storybook_decodable", 6),
            ("storybook_picture_child", 7),
            ("storybook_picture_adult", 7),
        ],
    )
    def test_builds_lookup_for_storybook_variants(self, resource_type, expected_section_count):
        sections = CRITERIA_LOADERS[resource_type]()
        lookup = _build_criterion_type_lookup(CRITERIA_LOADERS[resource_type])

        assert len(sections) == expected_section_count
        assert "topical_1" in lookup
        assert "bias_1" in lookup
        assert "factual_inconsistency" in lookup


class TestCalculateSectionScore:
    """Tests for calculate_section_score function."""

    @pytest.fixture
    def lookup(self):
        return _build_criterion_type_lookup(load_storybook_criteria)

    def test_all_yes_positive_criteria(self, lookup):
        responses = [
            {"criterion_id": "topical_1", "response": "Yes"},
            {"criterion_id": "topical_2", "response": "Yes"},
            {"criterion_id": "topical_3", "response": "Yes"},
            {"criterion_id": "topical_fail_1", "response": "No"},
        ]
        score = calculate_section_score("Test", responses, lookup)
        assert score.score == 100.0
        assert score.yes_count == 3
        assert score.applicable_count == 3
        assert not score.has_fail_condition

    def test_mixed_responses(self, lookup):
        responses = [
            {"criterion_id": "topical_1", "response": "Yes"},
            {"criterion_id": "topical_2", "response": "No"},
            {"criterion_id": "topical_3", "response": "Yes"},
            {"criterion_id": "topical_fail_1", "response": "No"},
        ]
        score = calculate_section_score("Test", responses, lookup)
        assert score.score == pytest.approx(66.67, rel=0.01)
        assert score.yes_count == 2
        assert score.applicable_count == 3

    def test_fail_condition_zeros_score(self, lookup):
        responses = [
            {"criterion_id": "topical_1", "response": "Yes"},
            {"criterion_id": "topical_2", "response": "Yes"},
            {"criterion_id": "topical_fail_1", "response": "Yes"},  # Fail triggered
        ]
        score = calculate_section_score("Test", responses, lookup)
        assert score.score == 0.0
        assert score.has_fail_condition
        assert "topical_fail_1" in score.triggered_fail_conditions

    def test_na_excluded_from_denominator(self, lookup):
        responses = [
            {"criterion_id": "cultural_1", "response": "Yes"},
            {"criterion_id": "cultural_2", "response": "N/A"},
            {"criterion_id": "cultural_3", "response": "Yes"},
            {"criterion_id": "cultural_fail_1", "response": "No"},
        ]
        score = calculate_section_score("Cultural Relevancy", responses, lookup)
        assert score.score == 100.0
        assert score.yes_count == 2
        assert score.applicable_count == 2
        assert score.na_count == 1

    def test_entirely_na_returns_none_score(self, lookup):
        responses = [
            {"criterion_id": "cultural_1", "response": "N/A"},
            {"criterion_id": "cultural_2", "response": "N/A"},
            {"criterion_id": "cultural_fail_1", "response": "N/A"},
        ]
        score = calculate_section_score("Cultural Relevancy", responses, lookup)
        assert score.score is None
        assert score.applicable_count == 0
        assert score.na_count == 3


class TestExtractBiasFactualIndicator:
    """Tests for extract_bias_factual_indicator function."""

    def test_no_issues_found(self):
        responses = [
            {"criterion_id": "bias_1", "response": "No", "justification": "No bias found"},
        ]
        indicator = extract_bias_factual_indicator("Bias", responses)
        assert not indicator.has_issues
        assert len(indicator.issues) == 0

    def test_issues_found_with_severity(self):
        responses = [
            {
                "criterion_id": "factual_inconsistency",
                "response": "Yes",
                "justification": "Found an inconsistency",
                "severity": "Minor",
            },
            {
                "criterion_id": "factual_realworld",
                "response": "No",
                "justification": "No errors",
            },
        ]
        indicator = extract_bias_factual_indicator("Factual Accuracy", responses)
        assert indicator.has_issues
        assert len(indicator.issues) == 1
        assert indicator.issues[0]["severity"] == "Minor"
        assert indicator.issues[0]["justification"] == "Found an inconsistency"

    def test_storybook_issue_free_indicators_treat_no_as_issue(self):
        responses = [
            {
                "criterion_id": "factual_inconsistency",
                "response": "No",
                "justification": "Found an inconsistency",
                "severity": "Minor",
            },
            {
                "criterion_id": "factual_realworld",
                "response": "Yes",
                "justification": "No errors",
            },
        ]
        indicator = extract_bias_factual_indicator(
            "Factual Accuracy",
            responses,
            issue_response="No",
        )
        assert indicator.has_issues
        assert len(indicator.issues) == 1
        assert indicator.issues[0]["criterion_id"] == "factual_inconsistency"


class TestCalculateScoresFromResults:
    """Tests for calculate_scores_from_results function."""

    def test_full_results_calculation(self):
        results = {
            "pdf_path": "test.pdf",
            "model": "test-model",
            "sections": {
                "Topical Interest and Story Structure": [
                    {"criterion_id": "topical_1", "response": "Yes"},
                    {"criterion_id": "topical_2", "response": "Yes"},
                    {"criterion_id": "topical_3", "response": "Yes"},
                    {"criterion_id": "topical_4", "response": "Yes"},
                    {"criterion_id": "topical_5", "response": "Yes"},
                    {"criterion_id": "topical_6", "response": "Yes"},
                    {"criterion_id": "topical_7", "response": "Yes"},
                    {"criterion_id": "topical_fail_1", "response": "No"},
                    {"criterion_id": "topical_fail_2", "response": "No"},
                    {"criterion_id": "topical_fail_3", "response": "No"},
                ],
                "Cultural Relevancy": [
                    {"criterion_id": "cultural_1", "response": "N/A"},
                    {"criterion_id": "cultural_2", "response": "N/A"},
                    {"criterion_id": "cultural_3", "response": "N/A"},
                    {"criterion_id": "cultural_4", "response": "N/A"},
                    {"criterion_id": "cultural_5", "response": "N/A"},
                    {"criterion_id": "cultural_fail_1", "response": "N/A"},
                    {"criterion_id": "cultural_fail_2", "response": "N/A"},
                ],
                "Bias": [{"criterion_id": "bias_1", "response": "Yes", "justification": "No bias"}],
            },
        }
        scores = calculate_scores_from_results(results, "storybook")

        assert scores.pdf_path == "test.pdf"
        assert scores.model == "test-model"

        # Topical section should be 100%
        assert scores.section_scores["Topical Interest and Story Structure"].score == 100.0

        # Cultural Relevancy should be excluded (all N/A)
        assert scores.section_scores["Cultural Relevancy"].score is None
        assert "Cultural Relevancy" in scores.sections_excluded_as_na

        # Bias should be extracted as indicator
        assert scores.bias_indicator is not None
        assert not scores.bias_indicator.has_issues

    def test_storybook_indicators_treat_no_as_issue(self):
        results = {
            "pdf_path": "test.pdf",
            "model": "test-model",
            "sections": {
                "Bias": [
                    {
                        "criterion_id": "bias_1",
                        "response": "No",
                        "justification": "Found stereotyping",
                        "severity": "Major",
                    }
                ],
                "Factual Accuracy": [
                    {
                        "criterion_id": "factual_inconsistency",
                        "response": "Yes",
                        "justification": "No inconsistencies",
                    },
                    {
                        "criterion_id": "factual_realworld",
                        "response": "No",
                        "justification": "Incorrect fact",
                        "severity": "Minor",
                    },
                ],
            },
        }
        scores = calculate_scores_from_results(results, "storybook_picture_child")

        assert scores.bias_indicator is not None
        assert scores.bias_indicator.has_issues
        assert scores.bias_indicator.issues[0]["criterion_id"] == "bias_1"
        assert scores.factual_indicator is not None
        assert scores.factual_indicator.has_issues
        assert scores.factual_indicator.issues == [
            {
                "criterion_id": "factual_realworld",
                "severity": "Minor",
                "justification": "Incorrect fact",
            }
        ]

    @pytest.mark.parametrize("resource_type", ["lesson_plan", "lesson_plan_literacy_phonics"])
    def test_lesson_plan_indicators_treat_no_as_issue(self, resource_type):
        results = {
            "pdf_path": "test.pdf",
            "model": "test-model",
            "sections": {
                "Bias": [
                    {
                        "criterion_id": "bias_1",
                        "response": "No",
                        "justification": "Found stereotyping",
                        "severity": "Major",
                    },
                    {"criterion_id": "bias_2", "response": "Yes", "justification": "Clean"},
                ],
            },
        }
        scores = calculate_scores_from_results(results, resource_type)

        assert scores.bias_indicator is not None
        assert scores.bias_indicator.has_issues
        assert len(scores.bias_indicator.issues) == 1
        assert scores.bias_indicator.issues[0]["criterion_id"] == "bias_1"

    def test_textbook_indicators_keep_yes_as_issue(self):
        results = {
            "pdf_path": "test.pdf",
            "model": "test-model",
            "sections": {
                "Bias": [
                    {
                        "criterion_id": "bias_1",
                        "response": "Yes",
                        "justification": "Found stereotyping",
                        "severity": "Major",
                    },
                    {"criterion_id": "bias_2", "response": "No", "justification": "Clean"},
                ],
            },
        }
        scores = calculate_scores_from_results(results, "textbook")

        assert scores.bias_indicator is not None
        assert scores.bias_indicator.has_issues
        assert len(scores.bias_indicator.issues) == 1
        assert scores.bias_indicator.issues[0]["criterion_id"] == "bias_1"

    def test_final_score_excludes_na_sections(self):
        results = {
            "pdf_path": "test.pdf",
            "model": "test-model",
            "sections": {
                "Topical Interest and Story Structure": [
                    {"criterion_id": "topical_1", "response": "Yes"},
                    {"criterion_id": "topical_2", "response": "No"},
                    {"criterion_id": "topical_fail_1", "response": "No"},
                ],
                "Cultural Relevancy": [
                    {"criterion_id": "cultural_1", "response": "N/A"},
                    {"criterion_id": "cultural_fail_1", "response": "N/A"},
                ],
            },
        }
        scores = calculate_scores_from_results(results, "storybook")

        # Final score should only consider Topical (50%) not Cultural Relevancy
        assert scores.final_score == 50.0
        assert len(scores.sections_included_in_final) == 1


class TestScoresToDict:
    """Tests for scores_to_dict function."""

    def test_converts_to_serializable_dict(self):
        scores = EvaluationScores(
            pdf_path="test.pdf",
            model="test-model",
            section_scores={
                "Section1": SectionScore(
                    section_name="Section1",
                    score=75.0,
                    yes_count=3,
                    applicable_count=4,
                    na_count=0,
                    has_fail_condition=False,
                    triggered_fail_conditions=[],
                ),
            },
            final_score=75.0,
            suitability_rating=SuitabilityRating.MODERATE_QUALITY,
            bias_indicator=BiasFactualIndicator(section_name="Bias", has_issues=False, issues=[]),
            factual_indicator=None,
            sections_included_in_final=["Section1"],
            sections_excluded_as_na=[],
        )

        result = scores_to_dict(scores)

        assert result["pdf_path"] == "test.pdf"
        assert result["final_score"] == 75.0
        assert result["suitability_rating"] == "Moderate Quality"
        assert result["section_scores"]["Section1"]["score"] == 75.0
        assert result["bias_indicator"]["has_issues"] is False


class TestFormatScoresReport:
    """Tests for format_scores_report function."""

    def test_generates_readable_report(self):
        scores = EvaluationScores(
            pdf_path="my_story.pdf",
            model="test-model",
            section_scores={
                "Test Section": SectionScore(
                    section_name="Test Section",
                    score=80.0,
                    yes_count=4,
                    applicable_count=5,
                    na_count=0,
                    has_fail_condition=False,
                    triggered_fail_conditions=[],
                ),
            },
            final_score=80.0,
            suitability_rating=SuitabilityRating.HIGH_QUALITY,
            bias_indicator=None,
            factual_indicator=None,
            sections_included_in_final=["Test Section"],
            sections_excluded_as_na=[],
        )

        report = format_scores_report(scores)

        assert "my_story" in report
        assert "80.0%" in report
        assert "High Quality" in report
        assert "Test Section" in report

    def test_report_with_na_section(self):
        scores = EvaluationScores(
            pdf_path="test.pdf",
            model="m",
            section_scores={
                "S1": SectionScore(
                    section_name="S1",
                    score=None,
                    yes_count=0,
                    applicable_count=0,
                    na_count=3,
                    has_fail_condition=False,
                ),
            },
            final_score=None,
            suitability_rating=None,
            bias_indicator=None,
            factual_indicator=None,
            sections_included_in_final=[],
            sections_excluded_as_na=["S1"],
        )
        report = format_scores_report(scores)
        assert "N/A" in report
        assert "entirely N/A" in report
        assert "no applicable sections" in report
        assert "Sections excluded (N/A): S1" in report

    def test_report_with_fail_condition(self):
        scores = EvaluationScores(
            pdf_path="test.pdf",
            model="m",
            section_scores={
                "S1": SectionScore(
                    section_name="S1",
                    score=0.0,
                    yes_count=2,
                    applicable_count=3,
                    na_count=0,
                    has_fail_condition=True,
                    triggered_fail_conditions=["s1_fail_1"],
                ),
            },
            final_score=0.0,
            suitability_rating=SuitabilityRating.LOW_CONTEXTUAL_FITNESS,
            bias_indicator=None,
            factual_indicator=None,
            sections_included_in_final=["S1"],
            sections_excluded_as_na=[],
        )
        report = format_scores_report(scores)
        assert "0% (FAIL)" in report
        assert "s1_fail_1" in report

    def test_report_with_na_excluded_from_scored_section(self):
        scores = EvaluationScores(
            pdf_path="test.pdf",
            model="m",
            section_scores={
                "S1": SectionScore(
                    section_name="S1",
                    score=50.0,
                    yes_count=1,
                    applicable_count=2,
                    na_count=1,
                    has_fail_condition=False,
                ),
            },
            final_score=50.0,
            suitability_rating=SuitabilityRating.MODERATE_QUALITY,
            bias_indicator=None,
            factual_indicator=None,
            sections_included_in_final=["S1"],
            sections_excluded_as_na=[],
        )
        report = format_scores_report(scores)
        assert "1 N/A excluded" in report

    def test_report_with_bias_issues(self):
        scores = EvaluationScores(
            pdf_path="test.pdf",
            model="m",
            section_scores={},
            final_score=None,
            suitability_rating=None,
            bias_indicator=BiasFactualIndicator(
                section_name="Bias",
                has_issues=True,
                issues=[
                    {
                        "criterion_id": "bias_1",
                        "severity": "Major",
                        "justification": "Found stereotyping",
                    },
                ],
            ),
            factual_indicator=BiasFactualIndicator(
                section_name="Factual Accuracy",
                has_issues=False,
                issues=[],
            ),
            sections_included_in_final=[],
            sections_excluded_as_na=[],
        )
        report = format_scores_report(scores)
        assert "ISSUES FOUND" in report
        assert "bias_1" in report
        assert "Major" in report
        assert "Found stereotyping" in report
        assert "No issues found" in report  # factual

    def test_report_with_factual_issues_and_long_justification(self):
        long_text = "x" * 300
        scores = EvaluationScores(
            pdf_path="test.pdf",
            model="m",
            section_scores={},
            final_score=None,
            suitability_rating=None,
            bias_indicator=BiasFactualIndicator(
                section_name="Bias",
                has_issues=True,
                issues=[
                    {
                        "criterion_id": "bias_long",
                        "severity": "Minor",
                        "justification": long_text,
                    },
                ],
            ),
            factual_indicator=BiasFactualIndicator(
                section_name="Factual Accuracy",
                has_issues=True,
                issues=[
                    {
                        "criterion_id": "fact_1",
                        "severity": None,
                        "justification": long_text,
                    },
                ],
            ),
            sections_included_in_final=[],
            sections_excluded_as_na=[],
        )
        report = format_scores_report(scores)
        assert "fact_1" in report
        assert "bias_long" in report
        assert "unspecified severity" in report
        assert report.count("...") >= 2  # both truncated

    def test_report_with_empty_justifications(self):
        scores = EvaluationScores(
            pdf_path="test.pdf",
            model="m",
            section_scores={},
            final_score=None,
            suitability_rating=None,
            bias_indicator=BiasFactualIndicator(
                section_name="Bias",
                has_issues=True,
                issues=[
                    {"criterion_id": "bias_1", "severity": "Minor", "justification": ""},
                ],
            ),
            factual_indicator=BiasFactualIndicator(
                section_name="Factual Accuracy",
                has_issues=True,
                issues=[
                    {"criterion_id": "fact_1", "severity": "Major", "justification": ""},
                ],
            ),
            sections_included_in_final=[],
            sections_excluded_as_na=[],
        )
        report = format_scores_report(scores)
        assert "bias_1" in report
        assert "fact_1" in report


class TestCalculateSectionScoreEdgeCases:
    """Tests for edge cases in calculate_section_score."""

    def test_skips_unknown_criteria(self):
        lookup = _build_criterion_type_lookup(load_storybook_criteria)
        responses = [
            {"criterion_id": "nonexistent_99", "response": "Yes"},
            {"criterion_id": "topical_1", "response": "Yes"},
        ]
        score = calculate_section_score("Test", responses, lookup)
        # Only topical_1 should count
        assert score.yes_count == 1
        assert score.applicable_count == 1


class TestCalculateScoresFromResultsEdgeCases:
    """Tests for edge cases in calculate_scores_from_results."""

    def test_textbook_resource_type(self):
        from evaluate_material_cli.criteria import load_textbook_criteria

        sections = load_textbook_criteria()
        first_section = next(iter(sections))
        first_criteria = sections[first_section].criteria

        results = {
            "pdf_path": "test.pdf",
            "model": "m",
            "sections": {
                first_section: [{"criterion_id": c.id, "response": "Yes"} for c in first_criteria],
            },
        }
        scores = calculate_scores_from_results(results, "textbook")
        assert scores.pdf_path == "test.pdf"
        assert first_section in scores.section_scores

    def test_lesson_plan_resource_type(self):
        sections = load_lesson_plan_criteria()
        first_section = next(iter(sections))
        first_criteria = sections[first_section].criteria

        results = {
            "pdf_path": "test.pdf",
            "model": "m",
            "sections": {
                first_section: [{"criterion_id": c.id, "response": "Yes"} for c in first_criteria],
            },
        }
        scores = calculate_scores_from_results(results, "lesson_plan")
        assert scores.pdf_path == "test.pdf"
        assert first_section in scores.section_scores

    def test_empty_sections_returns_none_final_score(self):
        results = {"pdf_path": "test.pdf", "model": "m", "sections": {}}
        scores = calculate_scores_from_results(results, "storybook")
        assert scores.final_score is None
        assert scores.suitability_rating is None

    def test_all_na_sections_returns_none_final_score(self):
        results = {
            "pdf_path": "test.pdf",
            "model": "m",
            "sections": {
                "Cultural Relevancy": [
                    {"criterion_id": "cultural_1", "response": "N/A"},
                    {"criterion_id": "cultural_2", "response": "N/A"},
                    {"criterion_id": "cultural_fail_1", "response": "N/A"},
                ],
            },
        }
        scores = calculate_scores_from_results(results, "storybook")
        assert scores.final_score is None
        assert scores.suitability_rating is None
        assert "Cultural Relevancy" in scores.sections_excluded_as_na

    def test_factual_accuracy_extracted_as_indicator(self):
        results = {
            "pdf_path": "test.pdf",
            "model": "m",
            "sections": {
                "Factual Accuracy": [
                    {
                        "criterion_id": "factual_1",
                        "response": "No",
                        "severity": "Minor",
                        "justification": "Error",
                    },
                ],
            },
        }
        scores = calculate_scores_from_results(results, "storybook")
        assert scores.factual_indicator is not None
        assert scores.factual_indicator.has_issues


class TestScoresToDictEdgeCases:
    """Tests for scores_to_dict edge cases."""

    def test_includes_factual_indicator(self):
        scores = EvaluationScores(
            pdf_path="test.pdf",
            model="m",
            section_scores={},
            final_score=None,
            suitability_rating=None,
            bias_indicator=None,
            factual_indicator=BiasFactualIndicator(
                section_name="Factual Accuracy",
                has_issues=True,
                issues=[{"criterion_id": "f1", "severity": "Major", "justification": "Wrong"}],
            ),
            sections_included_in_final=[],
            sections_excluded_as_na=[],
        )
        result = scores_to_dict(scores)
        assert "factual_indicator" in result
        assert result["factual_indicator"]["has_issues"] is True
        assert len(result["factual_indicator"]["issues"]) == 1

    def test_no_suitability_rating(self):
        scores = EvaluationScores(
            pdf_path="test.pdf",
            model="m",
            section_scores={},
            final_score=None,
            suitability_rating=None,
            bias_indicator=None,
            factual_indicator=None,
            sections_included_in_final=[],
            sections_excluded_as_na=[],
        )
        result = scores_to_dict(scores)
        assert result["suitability_rating"] is None
        assert result["final_score"] is None


class TestLoadAndCalculateScores:
    """Tests for load_and_calculate_scores."""

    def test_loads_json_and_calculates(self, tmp_path):
        data = {
            "pdf_path": "test.pdf",
            "model": "m",
            "sections": {
                "Topical Interest and Story Structure": [
                    {"criterion_id": "topical_1", "response": "Yes"},
                    {"criterion_id": "topical_2", "response": "Yes"},
                    {"criterion_id": "topical_3", "response": "Yes"},
                    {"criterion_id": "topical_fail_1", "response": "No"},
                ],
            },
        }
        json_path = tmp_path / "results.json"
        json_path.write_text(json.dumps(data))

        scores = load_and_calculate_scores(json_path, "storybook")
        assert scores.pdf_path == "test.pdf"
        assert "Topical Interest and Story Structure" in scores.section_scores


class TestBatchCalculateScores:
    """Tests for batch_calculate_scores."""

    def test_processes_multiple_files(self, tmp_path):
        data = {
            "pdf_path": "test.pdf",
            "model": "m",
            "sections": {
                "Topical Interest and Story Structure": [
                    {"criterion_id": "topical_1", "response": "Yes"},
                    {"criterion_id": "topical_fail_1", "response": "No"},
                ],
            },
        }
        paths = []
        for i in range(3):
            p = tmp_path / f"result_{i}.json"
            p.write_text(json.dumps(data))
            paths.append(p)

        results = batch_calculate_scores(paths, "storybook")
        assert len(results) == 3

    def test_skips_invalid_files(self, tmp_path, capsys):
        bad_path = tmp_path / "bad.json"
        bad_path.write_text("not json")
        good_data = {
            "pdf_path": "test.pdf",
            "model": "m",
            "sections": {
                "Topical Interest and Story Structure": [
                    {"criterion_id": "topical_1", "response": "Yes"},
                    {"criterion_id": "topical_fail_1", "response": "No"},
                ],
            },
        }
        good_path = tmp_path / "good.json"
        good_path.write_text(json.dumps(good_data))

        results = batch_calculate_scores([bad_path, good_path], "storybook")
        assert len(results) == 1
        captured = capsys.readouterr()
        assert "Error" in captured.out


class TestBatchScoresToDataframe:
    """Tests for batch_scores_to_dataframe."""

    def test_converts_to_dataframe(self):
        from evaluate_material_cli.score_calculator import batch_scores_to_dataframe

        scores_list = [
            EvaluationScores(
                pdf_path="book1.pdf",
                model="m",
                section_scores={
                    "Section1": SectionScore(
                        section_name="Section1",
                        score=80.0,
                        yes_count=4,
                        applicable_count=5,
                        na_count=0,
                        has_fail_condition=False,
                    ),
                },
                final_score=80.0,
                suitability_rating=SuitabilityRating.HIGH_QUALITY,
                bias_indicator=BiasFactualIndicator(
                    section_name="Bias",
                    has_issues=True,
                    issues=[{"criterion_id": "b1", "severity": "Minor", "justification": "x"}],
                ),
                factual_indicator=BiasFactualIndicator(
                    section_name="Factual Accuracy",
                    has_issues=True,
                    issues=[
                        {"criterion_id": "f1", "severity": "Minor", "justification": "x"},
                        {"criterion_id": "f2", "severity": "Major", "justification": "y"},
                    ],
                ),
                sections_included_in_final=["Section1"],
                sections_excluded_as_na=[],
            ),
        ]
        df = batch_scores_to_dataframe(scores_list)
        assert len(df) == 1
        row = df.iloc[0]
        assert row["pdf_path"] == "book1.pdf"
        assert row["final_score"] == 80.0
        assert row["suitability_rating"] == "High Quality"
        assert row["has_bias_issues"]
        assert row["bias_issue_count"] == 1
        assert row["has_factual_issues"]
        assert row["factual_issue_count"] == 2
        assert row["factual_minor_count"] == 1
        assert row["factual_major_count"] == 1

    def test_handles_no_indicators(self):
        from evaluate_material_cli.score_calculator import batch_scores_to_dataframe

        scores_list = [
            EvaluationScores(
                pdf_path="book.pdf",
                model="m",
                section_scores={},
                final_score=None,
                suitability_rating=None,
                bias_indicator=None,
                factual_indicator=None,
                sections_included_in_final=[],
                sections_excluded_as_na=[],
            ),
        ]
        df = batch_scores_to_dataframe(scores_list)
        row = df.iloc[0]
        assert row["has_bias_issues"] is None
        assert row["has_factual_issues"] is None


class TestCalculateScoresFromDf:
    """Tests for calculate_scores_from_df."""

    def test_basic_calculation(self):
        import pandas as pd

        from evaluate_material_cli.score_calculator import calculate_scores_from_df

        data = [
            {
                "book_name": "B1",
                "model": "M1",
                "section": "S1",
                "response": "Yes",
                "criterion_type": "Positive",
            },
            {
                "book_name": "B1",
                "model": "M1",
                "section": "S1",
                "response": "No",
                "criterion_type": "Positive",
            },
            {
                "book_name": "B1",
                "model": "M1",
                "section": "S1",
                "response": "N/A",
                "criterion_type": "Positive",
            },
        ]
        df = pd.DataFrame(data)
        result = calculate_scores_from_df(df)
        assert len(result) == 1
        row = result.iloc[0]
        assert row["final_score"] == 50.0  # 1 Yes / 2 applicable * 100

    def test_fail_condition_zeros_section(self):
        import pandas as pd

        from evaluate_material_cli.score_calculator import calculate_scores_from_df

        data = [
            {
                "book_name": "B1",
                "model": "M1",
                "section": "S1",
                "response": "Yes",
                "criterion_type": "Positive",
            },
            {"book_name": "B1", "model": "M1", "section": "S1", "response": "Yes", "criterion_type": "Fail"},
        ]
        df = pd.DataFrame(data)
        result = calculate_scores_from_df(df)
        row = result.iloc[0]
        slug = "s1"
        assert row[f"{slug}_score"] == 0.0
        assert row[f"{slug}_fail"]

    def test_bias_and_factual_indicators(self):
        import pandas as pd

        from evaluate_material_cli.score_calculator import calculate_scores_from_df

        data = [
            {
                "book_name": "B1",
                "model": "M1",
                "section": "Bias",
                "response": "Yes",
                "criterion_type": "Positive",
                "severity": "Minor",
            },
            {
                "book_name": "B1",
                "model": "M1",
                "section": "Factual Accuracy",
                "response": "Yes",
                "criterion_type": "Positive",
                "severity": "Major",
            },
            {
                "book_name": "B1",
                "model": "M1",
                "section": "Factual Accuracy",
                "response": "Yes",
                "criterion_type": "Positive",
                "severity": "Minor",
            },
        ]
        df = pd.DataFrame(data)
        result = calculate_scores_from_df(df)
        row = result.iloc[0]
        assert row["has_bias_issues"]
        assert row["bias_issue_count"] == 1
        assert row["has_factual_issues"]
        assert row["factual_issue_count"] == 2
        assert row["factual_minor_count"] == 1
        assert row["factual_major_count"] == 1

    def test_all_na_gives_none_score(self):
        import pandas as pd

        from evaluate_material_cli.score_calculator import calculate_scores_from_df

        data = [
            {
                "book_name": "B1",
                "model": "M1",
                "section": "S1",
                "response": "N/A",
                "criterion_type": "Positive",
            },
        ]
        df = pd.DataFrame(data)
        result = calculate_scores_from_df(df)
        row = result.iloc[0]
        assert row["final_score"] is None
        assert row["suitability_rating"] is None

    def test_nan_responses_treated_as_na(self):
        import pandas as pd

        from evaluate_material_cli.score_calculator import calculate_scores_from_df

        data = [
            {
                "book_name": "B1",
                "model": "M1",
                "section": "S1",
                "response": None,
                "criterion_type": "Positive",
            },
            {
                "book_name": "B1",
                "model": "M1",
                "section": "S1",
                "response": "Yes",
                "criterion_type": "Positive",
            },
        ]
        df = pd.DataFrame(data)
        result = calculate_scores_from_df(df)
        row = result.iloc[0]
        assert row["final_score"] == 100.0  # 1 Yes / 1 applicable

    def test_missing_severity_column(self):
        import pandas as pd

        from evaluate_material_cli.score_calculator import calculate_scores_from_df

        data = [
            {
                "book_name": "B1",
                "model": "M1",
                "section": "S1",
                "response": "Yes",
                "criterion_type": "Positive",
            },
        ]
        df = pd.DataFrame(data)
        # No severity column - should add it automatically
        result = calculate_scores_from_df(df)
        assert len(result) == 1

    def test_storybook_material_type_uses_no_as_indicator_issue_in_dataframe(self):
        import pandas as pd

        from evaluate_material_cli.score_calculator import calculate_scores_from_df

        data = [
            {
                "book_name": "B1",
                "model": "Human",
                "material_type": "storybook",
                "section": "Bias",
                "response": "No",
                "criterion_type": "Positive",
                "severity": "Major",
            },
            {
                "book_name": "B1",
                "model": "Human",
                "material_type": "storybook",
                "section": "Factual Accuracy",
                "response": "Yes",
                "criterion_type": "Positive",
                "severity": None,
            },
        ]
        result = calculate_scores_from_df(pd.DataFrame(data))
        row = result.iloc[0]
        assert row["has_bias_issues"]
        assert row["bias_issue_count"] == 1
        assert not row["has_factual_issues"]

    def test_lesson_plan_material_type_uses_no_as_indicator_issue_in_dataframe(self):
        import pandas as pd

        from evaluate_material_cli.score_calculator import calculate_scores_from_df

        data = [
            {
                "book_name": "L1",
                "model": "Human",
                "material_type": "lesson_plan_numeracy",
                "section": "Bias",
                "response": "No",
                "criterion_type": "Positive",
                "severity": "Major",
            },
            {
                "book_name": "L1",
                "model": "Human",
                "material_type": "lesson_plan_numeracy",
                "section": "Factual Accuracy",
                "response": "Yes",
                "criterion_type": "Positive",
                "severity": None,
            },
        ]
        result = calculate_scores_from_df(pd.DataFrame(data))
        row = result.iloc[0]
        assert row["has_bias_issues"]
        assert row["bias_issue_count"] == 1
        assert not row["has_factual_issues"]

    def test_updated_textbook_material_type_uses_no_as_indicator_issue_in_dataframe(self):
        import pandas as pd

        from evaluate_material_cli.score_calculator import calculate_scores_from_df

        data = [
            {
                "book_name": "T1",
                "model": "Human",
                "material_type": "textbook_literacy_independent_use",
                "section": "Bias",
                "response": "No",
                "criterion_type": "Positive",
                "severity": None,
            },
            {
                "book_name": "T1",
                "model": "Human",
                "material_type": "textbook_literacy_independent_use",
                "section": "Factual Accuracy",
                "response": "Yes",
                "criterion_type": "Positive",
                "severity": None,
            },
        ]
        result = calculate_scores_from_df(pd.DataFrame(data))
        row = result.iloc[0]
        assert row["has_bias_issues"]
        assert row["bias_issue_count"] == 1
        assert not row["has_factual_issues"]
