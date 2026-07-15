"""Tests for the unified criteria module (Pydantic models + YAML loader)."""

from pathlib import Path

import pytest
from pydantic import ValidationError

from evaluate_material_cli.criteria import (
    Criterion,
    CriterionType,
    EvaluationType,
    Section,
    count_criteria,
    get_all_criteria,
    get_criteria_by_section,
    get_holistic_criteria,
    get_per_lesson_criteria,
    get_section_names,
    load_lesson_plan_criteria,
    load_lesson_plan_literacy_grammar_criteria,
    load_lesson_plan_literacy_handwriting_criteria,
    load_lesson_plan_literacy_phonics_criteria,
    load_lesson_plan_literacy_reading_comprehension_criteria,
    load_lesson_plan_literacy_vocabulary_criteria,
    load_lesson_plan_literacy_writing_criteria,
    load_lesson_plan_numeracy_criteria,
    load_rubric,
    load_storybook_criteria,
    load_storybook_decodable_criteria,
    load_storybook_picture_adult_criteria,
    load_storybook_picture_child_criteria,
    load_textbook_criteria,
    load_textbook_literacy_independent_use_criteria,
    load_textbook_literacy_teacher_mediated_criteria,
    load_textbook_numeracy_independent_use_criteria,
    load_textbook_numeracy_teacher_mediated_criteria,
)

RUBRICS_DIR = Path(__file__).resolve().parents[1] / "rubrics"


class TestCriterionType:
    """Tests for CriterionType enum."""

    def test_positive_value(self):
        assert CriterionType.POSITIVE.value == "positive"

    def test_fail_condition_value(self):
        assert CriterionType.FAIL_CONDITION.value == "fail_condition"

    def test_coerces_from_string(self):
        c = Criterion(
            id="test_1",
            question="Test?",
            criterion_type="positive",
            allows_na=False,
        )
        assert c.criterion_type is CriterionType.POSITIVE

    def test_coerces_fail_condition_from_string(self):
        c = Criterion(
            id="test_1",
            question="Test?",
            criterion_type="fail_condition",
            allows_na=False,
        )
        assert c.criterion_type is CriterionType.FAIL_CONDITION


class TestEvaluationType:
    """Tests for EvaluationType enum."""

    def test_holistic_value(self):
        assert EvaluationType.HOLISTIC.value == "holistic"

    def test_per_lesson_value(self):
        assert EvaluationType.PER_LESSON.value == "per_lesson"

    def test_coerces_from_string(self):
        c = Criterion(
            id="test_1",
            question="Test?",
            criterion_type="positive",
            allows_na=False,
            evaluation_type="holistic",
        )
        assert c.evaluation_type is EvaluationType.HOLISTIC


class TestCriterionModel:
    """Tests for the Criterion Pydantic model."""

    def test_validates_required_fields(self):
        c = Criterion(
            id="test_1",
            question="Is this a test?",
            criterion_type=CriterionType.POSITIVE,
            allows_na=False,
        )
        assert c.id == "test_1"
        assert c.question == "Is this a test?"
        assert c.criterion_type is CriterionType.POSITIVE
        assert c.allows_na is False

    def test_evaluation_type_defaults_to_none(self):
        c = Criterion(
            id="test_1",
            question="Test?",
            criterion_type=CriterionType.POSITIVE,
            allows_na=False,
        )
        assert c.evaluation_type is None

    def test_accepts_optional_evaluation_type(self):
        c = Criterion(
            id="test_1",
            question="Test?",
            criterion_type=CriterionType.POSITIVE,
            allows_na=False,
            evaluation_type=EvaluationType.HOLISTIC,
        )
        assert c.evaluation_type is EvaluationType.HOLISTIC

    def test_rejects_missing_id(self):
        with pytest.raises(ValidationError):
            Criterion(
                question="Test?",
                criterion_type=CriterionType.POSITIVE,
                allows_na=False,
            )

    def test_rejects_missing_question(self):
        with pytest.raises(ValidationError):
            Criterion(
                id="test_1",
                criterion_type=CriterionType.POSITIVE,
                allows_na=False,
            )

    def test_rejects_missing_criterion_type(self):
        with pytest.raises(ValidationError):
            Criterion(
                id="test_1",
                question="Test?",
                allows_na=False,
            )

    def test_rejects_missing_allows_na(self):
        with pytest.raises(ValidationError):
            Criterion(
                id="test_1",
                question="Test?",
                criterion_type=CriterionType.POSITIVE,
            )

    def test_rejects_invalid_criterion_type(self):
        with pytest.raises(ValidationError):
            Criterion(
                id="test_1",
                question="Test?",
                criterion_type="invalid_type",
                allows_na=False,
            )

    def test_rejects_invalid_evaluation_type(self):
        with pytest.raises(ValidationError):
            Criterion(
                id="test_1",
                question="Test?",
                criterion_type="positive",
                allows_na=False,
                evaluation_type="invalid_type",
            )


class TestSectionModel:
    """Tests for the Section Pydantic model."""

    def test_validates_required_fields(self):
        s = Section(
            name="Test Section",
            criteria=[
                Criterion(
                    id="test_1",
                    question="Test?",
                    criterion_type=CriterionType.POSITIVE,
                    allows_na=False,
                )
            ],
            allows_na=False,
            gating_question=None,
            section_preface=None,
            requires_justification=False,
        )
        assert s.name == "Test Section"
        assert len(s.criteria) == 1
        assert s.allows_na is False
        assert s.gating_question is None
        assert s.section_preface is None
        assert s.requires_justification is False

    def test_accepts_gating_question(self):
        s = Section(
            name="Test",
            criteria=[],
            allows_na=True,
            gating_question="Is this applicable?",
            section_preface="Some preface",
            requires_justification=True,
        )
        assert s.gating_question == "Is this applicable?"
        assert s.section_preface == "Some preface"
        assert s.requires_justification is True

    def test_rejects_missing_name(self):
        with pytest.raises(ValidationError):
            Section(
                criteria=[],
                allows_na=False,
                gating_question=None,
                section_preface=None,
                requires_justification=False,
            )


class TestLoadRubric:
    """Tests for the load_rubric YAML loader."""

    def test_loads_valid_yaml(self, tmp_path):
        yaml_file = tmp_path / "test_rubric.yaml"
        yaml_file.write_text(
            """\
Test Section:
  name: Test Section
  allows_na: false
  gating_question: null
  section_preface: null
  requires_justification: false
  criteria:
    - id: test_1
      question: "Is this a test?"
      criterion_type: positive
      allows_na: false
    - id: test_fail_1
      question: "Does it fail?"
      criterion_type: fail_condition
      allows_na: false
"""
        )
        result = load_rubric(yaml_file)
        assert isinstance(result, dict)
        assert "Test Section" in result
        section = result["Test Section"]
        assert isinstance(section, Section)
        assert section.name == "Test Section"
        assert len(section.criteria) == 2
        assert section.criteria[0].id == "test_1"
        assert section.criteria[0].criterion_type is CriterionType.POSITIVE
        assert section.criteria[1].criterion_type is CriterionType.FAIL_CONDITION

    def test_loads_yaml_with_evaluation_type(self, tmp_path):
        yaml_file = tmp_path / "test_rubric.yaml"
        yaml_file.write_text(
            """\
Section:
  name: Section
  allows_na: false
  gating_question: null
  section_preface: null
  requires_justification: false
  criteria:
    - id: s_1
      question: "Holistic check?"
      criterion_type: positive
      allows_na: false
      evaluation_type: holistic
    - id: s_2
      question: "Per lesson check?"
      criterion_type: positive
      allows_na: false
      evaluation_type: per_lesson
"""
        )
        result = load_rubric(yaml_file)
        assert result["Section"].criteria[0].evaluation_type is EvaluationType.HOLISTIC
        assert result["Section"].criteria[1].evaluation_type is EvaluationType.PER_LESSON

    def test_raises_file_not_found(self):
        from pathlib import Path

        with pytest.raises(FileNotFoundError):
            load_rubric(Path("/nonexistent/rubric.yaml"))

    def test_raises_validation_error_on_missing_fields(self, tmp_path):
        yaml_file = tmp_path / "bad_rubric.yaml"
        yaml_file.write_text(
            """\
Bad Section:
  name: Bad Section
  criteria:
    - id: b_1
      question: "Missing fields"
"""
        )
        with pytest.raises(ValidationError):
            load_rubric(yaml_file)

    def test_raises_validation_error_on_bad_enum(self, tmp_path):
        yaml_file = tmp_path / "bad_rubric.yaml"
        yaml_file.write_text(
            """\
Section:
  name: Section
  allows_na: false
  gating_question: null
  section_preface: null
  requires_justification: false
  criteria:
    - id: s_1
      question: "Bad type"
      criterion_type: bad_value
      allows_na: false
"""
        )
        with pytest.raises(ValidationError):
            load_rubric(yaml_file)


# --- Storybook rubric tests ---


class TestStorybookRubric:
    """Tests for the storybook YAML rubric."""

    @pytest.fixture()
    def sections(self):
        return load_storybook_criteria()

    def test_returns_dict_of_sections(self, sections):
        assert isinstance(sections, dict)
        assert len(sections) > 0

    def test_expected_sections_exist(self, sections):
        expected = [
            "Topical Interest and Story Structure",
            "Cultural Relevancy",
            "Opportunities for Discussion",
            "Level and Complexity of Text",
            "Use of Illustrations",
            "Bias",
            "Factual Accuracy",
        ]
        for name in expected:
            assert name in sections, f"Expected section '{name}' not found"

    def test_all_criteria_have_unique_ids(self, sections):
        all_ids = [c.id for c in get_all_criteria(sections)]
        duplicates = [id_ for id_ in all_ids if all_ids.count(id_) > 1]
        assert not duplicates, f"Duplicate criterion IDs: {set(duplicates)}"

    def test_fail_conditions_have_fail_in_id(self, sections):
        for name, section in sections.items():
            for c in section.criteria:
                if c.criterion_type == CriterionType.FAIL_CONDITION:
                    assert "fail" in c.id.lower(), (
                        f"Fail condition '{c.id}' in '{name}' should have 'fail' in ID"
                    )

    def test_positive_criteria_dont_have_fail_in_id(self, sections):
        for name, section in sections.items():
            for c in section.criteria:
                if c.criterion_type == CriterionType.POSITIVE:
                    assert "fail" not in c.id.lower(), (
                        f"Positive criterion '{c.id}' in '{name}' should not have 'fail' in ID"
                    )

    def test_no_evaluation_type_fields(self, sections):
        for c in get_all_criteria(sections):
            assert c.evaluation_type is None, f"Storybook criterion '{c.id}' should not have evaluation_type"

    def test_cultural_relevancy_allows_na(self, sections):
        assert sections["Cultural Relevancy"].allows_na is True
        for c in sections["Cultural Relevancy"].criteria:
            assert c.allows_na is True, f"'{c.id}' in Cultural Relevancy should allow N/A"

    def test_cultural_relevancy_has_gating_question(self, sections):
        assert sections["Cultural Relevancy"].gating_question is not None

    def test_bias_requires_justification(self, sections):
        assert sections["Bias"].requires_justification is True

    def test_factual_accuracy_requires_justification(self, sections):
        assert sections["Factual Accuracy"].requires_justification is True

    def test_storybook_indicators_use_issue_free_questions(self, sections):
        assert sections["Bias"].criteria[0].question.startswith("Is the book free from bias?")
        factual_questions = [criterion.question for criterion in sections["Factual Accuracy"].criteria]
        assert factual_questions[0].startswith("Is the book free from internal inconsistencies")
        assert factual_questions[1].startswith("Is the book free from real-world factual information")
        assert factual_questions[2].startswith("Is the book free from one-sided claims")

    def test_criteria_counts(self, sections):
        counts = count_criteria(sections)
        assert counts["Topical Interest and Story Structure"] == {"positive": 7, "fail_condition": 3}
        assert counts["Cultural Relevancy"] == {"positive": 5, "fail_condition": 2}
        assert counts["Opportunities for Discussion"] == {"positive": 6, "fail_condition": 2}
        assert counts["Level and Complexity of Text"] == {"positive": 10, "fail_condition": 4}
        assert counts["Use of Illustrations"] == {"positive": 7, "fail_condition": 4}
        assert counts["Bias"] == {"positive": 1, "fail_condition": 0}
        assert counts["Factual Accuracy"] == {"positive": 3, "fail_condition": 0}


class TestStorybookHelpers:
    """Tests for helper functions with storybook rubric."""

    @pytest.fixture()
    def sections(self):
        return load_storybook_criteria()

    def test_get_all_criteria_count(self, sections):
        assert len(get_all_criteria(sections)) == 54

    def test_get_criteria_by_section(self, sections):
        criteria = get_criteria_by_section(sections, "Bias")
        assert len(criteria) == 1
        assert criteria[0].id == "bias_1"

    def test_get_criteria_by_section_raises_key_error(self, sections):
        with pytest.raises(KeyError):
            get_criteria_by_section(sections, "Nonexistent")

    def test_get_section_names(self, sections):
        names = get_section_names(sections)
        assert names == list(sections.keys())

    def test_count_criteria_total(self, sections):
        counts = count_criteria(sections)
        total = sum(c["positive"] + c["fail_condition"] for c in counts.values())
        assert total == 54


class TestStorybookVariantRubrics:
    """Tests for storybook purpose-specific YAML rubrics."""

    LOADERS = {
        "storybook_decodable": load_storybook_decodable_criteria,
        "storybook_picture_child": load_storybook_picture_child_criteria,
        "storybook_picture_adult": load_storybook_picture_adult_criteria,
    }

    EXPECTED_COUNTS = {
        "storybook_decodable": {
            "Topical Interest and Story Structure": {"positive": 4, "fail_condition": 1},
            "Opportunities for Discussion": {"positive": 3, "fail_condition": 0},
            "Level and Complexity of Text": {"positive": 11, "fail_condition": 4},
            "Use of Illustrations": {"positive": 6, "fail_condition": 2},
            "Bias": {"positive": 1, "fail_condition": 0},
            "Factual Accuracy": {"positive": 3, "fail_condition": 0},
        },
        "storybook_picture_child": {
            "Topical Interest and Story Structure": {"positive": 9, "fail_condition": 3},
            "Cultural Relevancy": {"positive": 7, "fail_condition": 2},
            "Opportunities for Discussion": {"positive": 3, "fail_condition": 2},
            "Level and Complexity of Text": {"positive": 8, "fail_condition": 4},
            "Use of Illustrations": {"positive": 8, "fail_condition": 3},
            "Bias": {"positive": 1, "fail_condition": 0},
            "Factual Accuracy": {"positive": 3, "fail_condition": 0},
        },
        "storybook_picture_adult": {
            "Topical Interest and Story Structure": {"positive": 9, "fail_condition": 3},
            "Cultural Relevancy": {"positive": 7, "fail_condition": 2},
            "Opportunities for Discussion": {"positive": 5, "fail_condition": 2},
            "Level and Complexity of Text": {"positive": 3, "fail_condition": 3},
            "Use of Illustrations": {"positive": 8, "fail_condition": 3},
            "Bias": {"positive": 1, "fail_condition": 0},
            "Factual Accuracy": {"positive": 3, "fail_condition": 0},
        },
    }

    @pytest.mark.parametrize("rubric_name", LOADERS.keys())
    def test_variant_counts_match_workbook_plus_indicators(self, rubric_name):
        sections = self.LOADERS[rubric_name]()
        assert count_criteria(sections) == self.EXPECTED_COUNTS[rubric_name]

    @pytest.mark.parametrize("loader", LOADERS.values(), ids=LOADERS.keys())
    def test_ids_are_unique_within_each_variant(self, loader):
        sections = loader()
        all_ids = [c.id for c in get_all_criteria(sections)]
        duplicates = [id_ for id_ in all_ids if all_ids.count(id_) > 1]
        assert not duplicates, f"Duplicate criterion IDs: {set(duplicates)}"

    @pytest.mark.parametrize("loader", LOADERS.values(), ids=LOADERS.keys())
    def test_fail_conditions_have_fail_in_id(self, loader):
        sections = loader()
        for section in sections.values():
            for criterion in section.criteria:
                if criterion.criterion_type == CriterionType.FAIL_CONDITION:
                    assert "fail" in criterion.id

    @pytest.mark.parametrize("loader", LOADERS.values(), ids=LOADERS.keys())
    def test_indicator_sections_are_composed_into_each_variant(self, loader):
        sections = loader()
        assert sections["Bias"].requires_justification is True
        assert sections["Factual Accuracy"].requires_justification is True
        assert sections["Bias"].criteria[0].id == "bias_1"
        assert sections["Bias"].criteria[0].question.startswith("Is the book free from bias?")
        assert sections["Factual Accuracy"].criteria[0].id == "factual_inconsistency"
        assert (
            sections["Factual Accuracy"]
            .criteria[0]
            .question.startswith("Is the book free from internal inconsistencies")
        )

    @pytest.mark.parametrize(
        "rubric_file",
        [
            "storybook.yaml",
            "storybook_decodable.yaml",
            "storybook_picture_child.yaml",
            "storybook_picture_adult.yaml",
        ],
    )
    def test_purpose_files_do_not_duplicate_common_indicators(self, rubric_file):
        sections = load_rubric(RUBRICS_DIR / rubric_file)
        assert "Bias" not in sections
        assert "Factual Accuracy" not in sections

    def test_decodable_has_no_cultural_relevancy_section(self):
        sections = load_storybook_decodable_criteria()
        assert "Cultural Relevancy" not in sections

    @pytest.mark.parametrize(
        "loader",
        [load_storybook_picture_child_criteria, load_storybook_picture_adult_criteria],
    )
    def test_picture_variants_use_selected_country_context_for_cultural_relevancy(self, loader):
        sections = loader()
        cultural = sections["Cultural Relevancy"]
        assert cultural.allows_na is True
        assert cultural.gating_question is None
        assert "selected country context" in cultural.section_preface
        assert "N/A" not in cultural.section_preface
        assert all(criterion.allows_na is False for criterion in cultural.criteria)
        assert all("N/A" not in criterion.question for criterion in cultural.criteria)


# --- Textbook rubric tests ---


class TestTextbookRubric:
    """Tests for the textbook YAML rubric."""

    @pytest.fixture()
    def sections(self):
        return load_textbook_criteria()

    def test_returns_dict_of_sections(self, sections):
        assert isinstance(sections, dict)
        assert len(sections) > 0

    def test_expected_sections_exist(self, sections):
        expected = [
            "Level and Complexity of Text",
            "Systematic Phonics and Language Progression",
            "Topical Relevancy",
            "Readability and Layout",
            "Use of Images",
            "Structure and Organisation",
            "Alignment Within and Between Lessons",
            "Practice and Instructional Exercises",
            "Opportunities for Deeper Learning",
            "Bias",
            "Factual Accuracy",
        ]
        for name in expected:
            assert name in sections, f"Expected section '{name}' not found"

    def test_all_criteria_have_unique_ids(self, sections):
        all_ids = [c.id for c in get_all_criteria(sections)]
        duplicates = [id_ for id_ in all_ids if all_ids.count(id_) > 1]
        assert not duplicates, f"Duplicate criterion IDs: {set(duplicates)}"

    def test_fail_conditions_have_fail_in_id(self, sections):
        for name, section in sections.items():
            for c in section.criteria:
                if c.criterion_type == CriterionType.FAIL_CONDITION:
                    assert "fail" in c.id.lower(), (
                        f"Fail condition '{c.id}' in '{name}' should have 'fail' in ID"
                    )

    def test_all_criteria_have_evaluation_type(self, sections):
        for c in get_all_criteria(sections):
            assert c.evaluation_type is not None, f"Textbook criterion '{c.id}' should have evaluation_type"

    def test_topical_relevancy_allows_na(self, sections):
        assert sections["Topical Relevancy"].allows_na is True
        for c in sections["Topical Relevancy"].criteria:
            assert c.allows_na is True, f"'{c.id}' in Topical Relevancy should allow N/A"

    def test_topical_relevancy_has_gating_question(self, sections):
        assert sections["Topical Relevancy"].gating_question is not None

    def test_bias_requires_justification(self, sections):
        assert sections["Bias"].requires_justification is True

    def test_factual_accuracy_requires_justification(self, sections):
        assert sections["Factual Accuracy"].requires_justification is True

    def test_criteria_counts(self, sections):
        counts = count_criteria(sections)
        assert counts["Level and Complexity of Text"] == {"positive": 6, "fail_condition": 2}
        assert counts["Systematic Phonics and Language Progression"] == {"positive": 4, "fail_condition": 2}
        assert counts["Topical Relevancy"] == {"positive": 4, "fail_condition": 1}
        assert counts["Readability and Layout"] == {"positive": 4, "fail_condition": 3}
        assert counts["Use of Images"] == {"positive": 5, "fail_condition": 2}
        assert counts["Structure and Organisation"] == {"positive": 3, "fail_condition": 2}
        assert counts["Alignment Within and Between Lessons"] == {"positive": 4, "fail_condition": 3}
        assert counts["Practice and Instructional Exercises"] == {"positive": 6, "fail_condition": 3}
        assert counts["Opportunities for Deeper Learning"] == {"positive": 4, "fail_condition": 2}
        assert counts["Bias"] == {"positive": 1, "fail_condition": 0}
        assert counts["Factual Accuracy"] == {"positive": 3, "fail_condition": 0}


class TestTextbookHelpers:
    """Tests for helper functions with textbook rubric."""

    @pytest.fixture()
    def sections(self):
        return load_textbook_criteria()

    def test_get_all_criteria_count(self, sections):
        assert len(get_all_criteria(sections)) == 64

    def test_get_holistic_criteria(self, sections):
        holistic = get_holistic_criteria(sections)
        assert len(holistic) > 0
        for c in holistic:
            assert c.evaluation_type is EvaluationType.HOLISTIC

    def test_get_per_lesson_criteria(self, sections):
        per_lesson = get_per_lesson_criteria(sections)
        assert len(per_lesson) > 0
        for c in per_lesson:
            assert c.evaluation_type is EvaluationType.PER_LESSON

    def test_holistic_and_per_lesson_are_exclusive(self, sections):
        holistic_ids = {c.id for c in get_holistic_criteria(sections)}
        per_lesson_ids = {c.id for c in get_per_lesson_criteria(sections)}
        assert not (holistic_ids & per_lesson_ids)

    def test_holistic_and_per_lesson_cover_all(self, sections):
        holistic = get_holistic_criteria(sections)
        per_lesson = get_per_lesson_criteria(sections)
        all_criteria = get_all_criteria(sections)
        assert len(holistic) + len(per_lesson) == len(all_criteria)

    def test_holistic_includes_level_criteria(self, sections):
        holistic = get_holistic_criteria(sections)
        level_ids = [c.id for c in holistic if c.id.startswith("level_")]
        assert len(level_ids) > 0

    def test_per_lesson_includes_layout_criteria(self, sections):
        per_lesson = get_per_lesson_criteria(sections)
        layout_ids = [c.id for c in per_lesson if c.id.startswith("layout_")]
        assert len(layout_ids) > 0


class TestUpdatedTextbookRubrics:
    """Tests for updated purpose-specific textbook YAML rubrics."""

    LOADERS = {
        "textbook_numeracy_independent_use": load_textbook_numeracy_independent_use_criteria,
        "textbook_numeracy_teacher_mediated": load_textbook_numeracy_teacher_mediated_criteria,
        "textbook_literacy_independent_use": load_textbook_literacy_independent_use_criteria,
        "textbook_literacy_teacher_mediated": load_textbook_literacy_teacher_mediated_criteria,
    }

    EXPECTED_COUNTS = {
        "textbook_numeracy_independent_use": 50,
        "textbook_numeracy_teacher_mediated": 48,
        "textbook_literacy_independent_use": 56,
        "textbook_literacy_teacher_mediated": 54,
    }

    @pytest.mark.parametrize("loader", LOADERS.values(), ids=LOADERS.keys())
    def test_updated_textbook_rubric_loads_common_indicators(self, loader):
        sections = loader()
        assert "Level and Complexity of Text" in sections
        assert "Topical Relevancy" in sections
        assert "Bias" in sections
        assert "Factual Accuracy" in sections
        assert sections["Bias"].requires_justification is True
        assert sections["Factual Accuracy"].requires_justification is True

    @pytest.mark.parametrize(("name", "loader"), LOADERS.items())
    def test_updated_textbook_criteria_counts(self, name, loader):
        sections = loader()
        assert len(get_all_criteria(sections)) == self.EXPECTED_COUNTS[name]

    @pytest.mark.parametrize("loader", LOADERS.values(), ids=LOADERS.keys())
    def test_updated_textbook_topical_relevancy_uses_selected_country_context(self, loader):
        sections = loader()
        topical = sections["Topical Relevancy"]
        assert topical.allows_na is True
        assert topical.gating_question is None
        assert "selected country context" in topical.section_preface
        assert all(criterion.allows_na is False for criterion in topical.criteria)
        assert all("N/A" not in criterion.question for criterion in topical.criteria)

    @pytest.mark.parametrize(
        ("loader", "expected_section"),
        [
            (load_textbook_numeracy_independent_use_criteria, "Numeracy Subject Specific Checks"),
            (load_textbook_numeracy_teacher_mediated_criteria, "Numeracy Subject Specific Checks"),
            (load_textbook_literacy_independent_use_criteria, "Literacy Subject Specific Checks"),
            (load_textbook_literacy_teacher_mediated_criteria, "Literacy Subject Specific Checks"),
        ],
    )
    def test_updated_textbook_has_subject_section(self, loader, expected_section):
        sections = loader()
        assert expected_section in sections

    @pytest.mark.parametrize(
        "rubric_file",
        [
            "textbook_numeracy_independent_use.yaml",
            "textbook_numeracy_teacher_mediated.yaml",
            "textbook_literacy_independent_use.yaml",
            "textbook_literacy_teacher_mediated.yaml",
        ],
    )
    def test_textbook_variant_files_do_not_duplicate_common_indicators(self, rubric_file):
        sections = load_rubric(RUBRICS_DIR / rubric_file)
        assert "Bias" not in sections
        assert "Factual Accuracy" not in sections


class TestLessonPlanRubric:
    """Tests for the lesson plan YAML rubric."""

    @pytest.fixture()
    def sections(self):
        return load_lesson_plan_criteria()

    def test_expected_sections_exist(self, sections):
        expected = [
            "Clarity of Learning Objectives",
            "Opportunities for Deeper Learning",
            "Assessments and Feedback",
            "Scaffolding and Differentiation",
            "Flow and Sequencing",
            "Interactivity and Engagement",
            "Use of Visual Aids",
            "Ease of Teacher Use and Modification",
            "Cultural Relevance and Representation",
            "Bias",
            "Factual Accuracy",
        ]
        for name in expected:
            assert name in sections, f"Expected section '{name}' not found"

    def test_cultural_relevance_has_gating_question(self, sections):
        assert sections["Cultural Relevance and Representation"].gating_question is not None

    def test_indicator_sections_require_justification(self, sections):
        assert sections["Bias"].requires_justification is True
        assert sections["Factual Accuracy"].requires_justification is True

    def test_indicators_use_issue_free_questions(self, sections):
        assert sections["Bias"].criteria[0].question.startswith("Is the resource free from bias?")
        factual_questions = [criterion.question for criterion in sections["Factual Accuracy"].criteria]
        assert factual_questions[0].startswith("Is the resource free from internal inconsistencies")
        assert factual_questions[1] == "Is the resource free from errors in academic content?"
        assert factual_questions[2].startswith("Is the resource free from one-sided claims")

    def test_criteria_counts(self, sections):
        counts = count_criteria(sections)
        assert counts["Clarity of Learning Objectives"] == {"positive": 5, "fail_condition": 3}
        assert counts["Flow and Sequencing"] == {"positive": 3, "fail_condition": 2}
        assert counts["Bias"] == {"positive": 1, "fail_condition": 0}
        assert counts["Factual Accuracy"] == {"positive": 3, "fail_condition": 0}


class TestUpdatedLessonPlanRubrics:
    """Tests for updated subject-specific lesson plan YAML rubrics."""

    LOADERS = {
        "lesson_plan_numeracy": load_lesson_plan_numeracy_criteria,
        "lesson_plan_literacy_phonics": load_lesson_plan_literacy_phonics_criteria,
        "lesson_plan_literacy_vocabulary": load_lesson_plan_literacy_vocabulary_criteria,
        "lesson_plan_literacy_grammar": load_lesson_plan_literacy_grammar_criteria,
        "lesson_plan_literacy_writing": load_lesson_plan_literacy_writing_criteria,
        "lesson_plan_literacy_reading_comprehension": (
            load_lesson_plan_literacy_reading_comprehension_criteria
        ),
        "lesson_plan_literacy_handwriting": load_lesson_plan_literacy_handwriting_criteria,
    }

    @pytest.mark.parametrize("loader", LOADERS.values(), ids=LOADERS.keys())
    def test_updated_rubric_loads_common_sections(self, loader):
        sections = loader()
        assert "Clarity of Learning Objectives" in sections
        assert "Use of Visual Aids" in sections
        assert "Cultural Relevance and Representation" in sections
        assert "Bias" in sections
        assert "Factual Accuracy" in sections
        assert all(section.gating_question is None for section in sections.values())

    @pytest.mark.parametrize("loader", LOADERS.values(), ids=LOADERS.keys())
    def test_country_context_gated_criteria_do_not_allow_llm_na(self, loader):
        sections = loader()

        visual_aids = sections["Use of Visual Aids"]
        visual_aids_by_id = {criterion.id: criterion for criterion in visual_aids.criteria}
        assert visual_aids_by_id["visual_aids_3"].allows_na is False
        assert visual_aids_by_id["visual_aids_fail_2"].allows_na is False
        assert "N/A" not in visual_aids.section_preface
        assert "N/A" not in visual_aids_by_id["visual_aids_3"].question
        assert "N/A" not in visual_aids_by_id["visual_aids_fail_2"].question

        cultural = sections["Cultural Relevance and Representation"]
        assert cultural.allows_na is True
        assert "N/A" not in cultural.section_preface
        assert all(criterion.allows_na is False for criterion in cultural.criteria)
        assert all("N/A" not in criterion.question for criterion in cultural.criteria)

    @pytest.mark.parametrize("loader", LOADERS.values(), ids=LOADERS.keys())
    def test_updated_indicators_use_issue_free_questions(self, loader):
        sections = loader()
        assert sections["Bias"].criteria[0].question.startswith("Is the resource free from bias?")
        factual_questions = [criterion.question for criterion in sections["Factual Accuracy"].criteria]
        assert factual_questions[0].startswith("Is the resource free from internal inconsistencies")
        assert factual_questions[1] == "Is the resource free from errors in academic content?"
        assert factual_questions[2].startswith("Is the resource free from one-sided claims")

    def test_numeracy_has_numeracy_and_no_literacy_section(self):
        sections = load_lesson_plan_numeracy_criteria()
        assert "Numeracy Subject-Specific Checks" in sections
        assert not any(name.startswith("Literacy Subject-Specific Checks") for name in sections)

    @pytest.mark.parametrize(
        ("loader", "expected_section"),
        [
            (
                load_lesson_plan_literacy_phonics_criteria,
                "Literacy Subject-Specific Checks - Phonics Decoding Phonological Awareness",
            ),
            (
                load_lesson_plan_literacy_vocabulary_criteria,
                "Literacy Subject-Specific Checks - Vocabulary",
            ),
            (
                load_lesson_plan_literacy_grammar_criteria,
                "Literacy Subject-Specific Checks - Grammar Sentence-level",
            ),
            (
                load_lesson_plan_literacy_writing_criteria,
                "Literacy Subject-Specific Checks - Writing Composition",
            ),
            (
                load_lesson_plan_literacy_reading_comprehension_criteria,
                "Literacy Subject-Specific Checks - Reading Comprehension",
            ),
            (
                load_lesson_plan_literacy_handwriting_criteria,
                "Literacy Subject-Specific Checks - Handwriting Letter Formation",
            ),
        ],
    )
    def test_literacy_variant_has_only_one_literacy_module(self, loader, expected_section):
        sections = loader()
        literacy_sections = [name for name in sections if name.startswith("Literacy Subject-Specific Checks")]
        assert literacy_sections == [expected_section]
        assert "Numeracy Subject-Specific Checks" not in sections
