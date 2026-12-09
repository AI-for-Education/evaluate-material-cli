"""Unified criteria module: Pydantic models and YAML loader for rubrics.

Loads reading-book, textbook, and lesson-plan rubric definitions from YAML
files and validates them with Pydantic models.
"""

from __future__ import annotations

from collections.abc import Callable
from enum import Enum
from functools import partial
from pathlib import Path
from typing import Literal, get_args

import yaml
from pydantic import BaseModel, model_validator

from ._resources import RESOURCE_ROOT

_RUBRICS_DIR = RESOURCE_ROOT / "rubrics"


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
    requires_severity: bool = False

    @model_validator(mode="after")
    def severity_requires_justification(self) -> Section:
        """Severity is only meaningful for criteria that also require justification."""
        if self.requires_severity and not self.requires_justification:
            raise ValueError("requires_severity requires requires_justification")
        return self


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


def load_criteria(material_type: MaterialType) -> dict[str, Section]:
    """Load a material's rubric files in order and validate every section."""
    sections = {}
    for filename in _RUBRIC_FILES[material_type]:
        sections.update(load_rubric(_RUBRICS_DIR / filename))
    return sections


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


MaterialType = Literal[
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
]

LEGACY_MATERIAL_TYPES = {"storybook", "textbook", "lesson_plan"}

# Material ID prefixes identify their reading-book, textbook, or lesson-plan family.
_MATERIAL_TYPES = get_args(MaterialType)
LESSON_PLAN_MATERIAL_TYPES = {
    material_type for material_type in _MATERIAL_TYPES if material_type.startswith("lesson_plan")
}
UPDATED_LESSON_PLAN_TYPES = LESSON_PLAN_MATERIAL_TYPES - LEGACY_MATERIAL_TYPES
UPDATED_TEXTBOOK_TYPES = {
    material_type for material_type in _MATERIAL_TYPES if material_type.startswith("textbook_")
}
STORYBOOK_MATERIAL_TYPES = {
    material_type for material_type in _MATERIAL_TYPES if material_type.startswith("storybook")
}
STORYBOOK_SELECTED_COUNTRY_TYPES = STORYBOOK_MATERIAL_TYPES - {"storybook", "storybook_decodable"}
SELECTED_COUNTRY_CONTEXT_TYPES = (
    UPDATED_LESSON_PLAN_TYPES | STORYBOOK_SELECTED_COUNTRY_TYPES | UPDATED_TEXTBOOK_TYPES
)
# The legacy textbook asks whether there is an issue; the other rubrics ask if it is absent.
ISSUE_FREE_INDICATOR_MATERIAL_TYPES = set(_MATERIAL_TYPES) - {"textbook"}
INDICATOR_SECTIONS = {"Bias", "Factual Accuracy"}

# Later files replace earlier definitions when a section name is shared.
_RUBRIC_FILES = {
    **{
        material_type: (f"{material_type}.yaml", "storybook_common.yaml")
        for material_type in STORYBOOK_MATERIAL_TYPES
    },
    **{
        material_type: (f"{material_type}.yaml", "textbook_common.yaml")
        for material_type in UPDATED_TEXTBOOK_TYPES
    },
    **{
        material_type: ("lesson_plan_subject_common.yaml", f"{material_type}.yaml")
        for material_type in UPDATED_LESSON_PLAN_TYPES
    },
    "textbook": ("textbook.yaml",),
    "lesson_plan": ("lesson_plan.yaml",),
}

CRITERIA_LOADERS: dict[MaterialType, Callable[[], dict[str, Section]]] = {
    material_type: partial(load_criteria, material_type) for material_type in _MATERIAL_TYPES
}
