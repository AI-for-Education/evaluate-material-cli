"""Unified criteria module: Pydantic models and YAML loader for rubrics.

Loads legacy storybook, textbook, and lesson-plan rubric definitions from YAML
files and validates them with Pydantic models.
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
    sections = load_rubric(_RUBRICS_DIR / "storybook.yaml")
    sections.update(load_rubric(_RUBRICS_DIR / "storybook_common.yaml"))
    return sections


def load_textbook_criteria() -> dict[str, Section]:
    """Load the textbook binary evaluation criteria from YAML."""
    return load_rubric(_RUBRICS_DIR / "textbook.yaml")


def load_lesson_plan_criteria() -> dict[str, Section]:
    """Load the legacy lesson-plan binary evaluation criteria from YAML."""
    return load_rubric(_RUBRICS_DIR / "lesson_plan.yaml")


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
