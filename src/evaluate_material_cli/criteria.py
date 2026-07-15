"""Unified criteria module: Pydantic models and YAML loader for rubrics.

Replaces storybook_binary_criteria.py and textbook_binary_criteria.py with
a single module that loads rubric definitions from YAML files and validates
them with Pydantic models.
"""

from enum import Enum
from pathlib import Path

import yaml
from pydantic import BaseModel

_RUBRICS_DIR = Path(__file__).parent.parent.parent / "rubrics"


class CriterionType(Enum):
    """Type of criterion for scoring logic."""

    POSITIVE = "positive"  # Yes = 1 point
    FAIL_CONDITION = "fail_condition"  # Yes = section score becomes 0


class EvaluationType(Enum):
    """Type of evaluation method for the criterion."""

    HOLISTIC = "holistic"  # Whole-book judgment
    PER_LESSON = "per_lesson"  # Per-lesson sampling (80% threshold for LLM)


class Criterion(BaseModel):
    """A single binary criterion."""

    id: str
    question: str
    criterion_type: CriterionType
    allows_na: bool
    evaluation_type: EvaluationType | None = None


class Section(BaseModel):
    """A section of the rubric."""

    name: str
    criteria: list[Criterion]
    allows_na: bool
    gating_question: str | None
    section_preface: str | None
    requires_justification: bool


def load_rubric(path: Path) -> dict[str, Section]:
    """Load and validate a rubric definition from a YAML file.

    Args:
        path: Path to the YAML rubric file.

    Returns:
        Dictionary mapping section names to validated Section models.

    Raises:
        FileNotFoundError: If the YAML file does not exist.
        pydantic.ValidationError: If the YAML data fails validation.
    """
    if not path.exists():
        raise FileNotFoundError(f"Rubric file not found: {path}")
    with open(path, encoding="utf-8") as f:
        data = yaml.safe_load(f)
    return {name: Section(**section_data) for name, section_data in data.items()}


def load_storybook_criteria() -> dict[str, Section]:
    """Load the storybook binary evaluation criteria from YAML."""
    return _load_storybook_purpose_criteria("storybook.yaml")


def _load_storybook_purpose_criteria(purpose_file: str) -> dict[str, Section]:
    """Load storybook purpose-specific criteria plus shared indicator sections."""
    sections = load_rubric(_RUBRICS_DIR / purpose_file)
    common_sections = load_rubric(_RUBRICS_DIR / "storybook_common.yaml")
    sections.update(common_sections)
    return sections


def load_storybook_decodable_criteria() -> dict[str, Section]:
    """Load storybook criteria for decodable books."""
    return _load_storybook_purpose_criteria("storybook_decodable.yaml")


def load_storybook_picture_child_criteria() -> dict[str, Section]:
    """Load storybook criteria for picture storybooks read by a child."""
    return _load_storybook_purpose_criteria("storybook_picture_child.yaml")


def load_storybook_picture_adult_criteria() -> dict[str, Section]:
    """Load storybook criteria for picture storybooks read by an adult."""
    return _load_storybook_purpose_criteria("storybook_picture_adult.yaml")


def load_textbook_criteria() -> dict[str, Section]:
    """Load the textbook binary evaluation criteria from YAML."""
    return load_rubric(_RUBRICS_DIR / "textbook.yaml")


def _load_textbook_variant_criteria(variant_file: str) -> dict[str, Section]:
    """Load a textbook variant plus shared indicator sections."""
    sections = load_rubric(_RUBRICS_DIR / variant_file)
    common_sections = load_rubric(_RUBRICS_DIR / "textbook_common.yaml")
    sections.update(common_sections)
    return sections


def load_textbook_numeracy_independent_use_criteria() -> dict[str, Section]:
    """Load textbook criteria for numeracy textbooks used independently by students."""
    return _load_textbook_variant_criteria("textbook_numeracy_independent_use.yaml")


def load_textbook_numeracy_teacher_mediated_criteria() -> dict[str, Section]:
    """Load textbook criteria for numeracy textbooks used with teacher mediation."""
    return _load_textbook_variant_criteria("textbook_numeracy_teacher_mediated.yaml")


def load_textbook_literacy_independent_use_criteria() -> dict[str, Section]:
    """Load textbook criteria for literacy textbooks used independently by students."""
    return _load_textbook_variant_criteria("textbook_literacy_independent_use.yaml")


def load_textbook_literacy_teacher_mediated_criteria() -> dict[str, Section]:
    """Load textbook criteria for literacy textbooks used with teacher mediation."""
    return _load_textbook_variant_criteria("textbook_literacy_teacher_mediated.yaml")


def load_lesson_plan_criteria() -> dict[str, Section]:
    """Load the lesson plan binary evaluation criteria from YAML."""
    return load_rubric(_RUBRICS_DIR / "lesson_plan.yaml")


def _load_lesson_plan_subject_criteria(subject_file: str) -> dict[str, Section]:
    """Load updated lesson plan common criteria plus one subject module."""
    sections = load_rubric(_RUBRICS_DIR / "lesson_plan_subject_common.yaml")
    subject_sections = load_rubric(_RUBRICS_DIR / subject_file)
    sections.update(subject_sections)
    return sections


def load_lesson_plan_numeracy_criteria() -> dict[str, Section]:
    """Load updated lesson plan criteria with numeracy checks."""
    return _load_lesson_plan_subject_criteria("lesson_plan_numeracy.yaml")


def load_lesson_plan_literacy_phonics_criteria() -> dict[str, Section]:
    """Load updated lesson plan criteria with phonics/decoding checks."""
    return _load_lesson_plan_subject_criteria("lesson_plan_literacy_phonics.yaml")


def load_lesson_plan_literacy_vocabulary_criteria() -> dict[str, Section]:
    """Load updated lesson plan criteria with vocabulary checks."""
    return _load_lesson_plan_subject_criteria("lesson_plan_literacy_vocabulary.yaml")


def load_lesson_plan_literacy_grammar_criteria() -> dict[str, Section]:
    """Load updated lesson plan criteria with grammar checks."""
    return _load_lesson_plan_subject_criteria("lesson_plan_literacy_grammar.yaml")


def load_lesson_plan_literacy_writing_criteria() -> dict[str, Section]:
    """Load updated lesson plan criteria with writing/composition checks."""
    return _load_lesson_plan_subject_criteria("lesson_plan_literacy_writing.yaml")


def load_lesson_plan_literacy_reading_comprehension_criteria() -> dict[str, Section]:
    """Load updated lesson plan criteria with reading comprehension checks."""
    return _load_lesson_plan_subject_criteria("lesson_plan_literacy_reading_comprehension.yaml")


def load_lesson_plan_literacy_handwriting_criteria() -> dict[str, Section]:
    """Load updated lesson plan criteria with handwriting checks."""
    return _load_lesson_plan_subject_criteria("lesson_plan_literacy_handwriting.yaml")


def get_all_criteria(sections: dict[str, Section]) -> list[Criterion]:
    """Get a flat list of all criteria across all sections."""
    return [c for section in sections.values() for c in section.criteria]


def get_criteria_by_section(sections: dict[str, Section], name: str) -> list[Criterion]:
    """Get all criteria for a specific section.

    Raises:
        KeyError: If section name is not found.
    """
    return sections[name].criteria


def get_section_names(sections: dict[str, Section]) -> list[str]:
    """Get the names of all sections in order."""
    return list(sections.keys())


def count_criteria(sections: dict[str, Section]) -> dict[str, dict[str, int]]:
    """Count criteria by section and type."""
    counts = {}
    for section_name, section in sections.items():
        positive = sum(1 for c in section.criteria if c.criterion_type == CriterionType.POSITIVE)
        fail = sum(1 for c in section.criteria if c.criterion_type == CriterionType.FAIL_CONDITION)
        counts[section_name] = {"positive": positive, "fail_condition": fail}
    return counts


def get_holistic_criteria(sections: dict[str, Section]) -> list[Criterion]:
    """Get all criteria with holistic evaluation type."""
    return [
        c
        for section in sections.values()
        for c in section.criteria
        if c.evaluation_type == EvaluationType.HOLISTIC
    ]


def get_per_lesson_criteria(sections: dict[str, Section]) -> list[Criterion]:
    """Get all criteria with per-lesson evaluation type."""
    return [
        c
        for section in sections.values()
        for c in section.criteria
        if c.evaluation_type == EvaluationType.PER_LESSON
    ]
