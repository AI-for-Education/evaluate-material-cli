"""Module for calculating derived scores from binary criterion results.

This module implements the scoring logic defined in the Binary Evaluation Rubrics
for both storybooks and textbooks. It converts raw binary responses into:
- Section scores (percentage of positive criteria met)
- Final scores (mean of section scores)
- Suitability ratings based on score thresholds

Bias and Factual Accuracy sections are kept separate as indicators, not included
in the main pedagogical score.
"""

import json
from collections.abc import Callable
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, Literal

from .criteria import (
    CriterionType,
    load_lesson_plan_criteria,
    load_lesson_plan_literacy_grammar_criteria,
    load_lesson_plan_literacy_handwriting_criteria,
    load_lesson_plan_literacy_phonics_criteria,
    load_lesson_plan_literacy_reading_comprehension_criteria,
    load_lesson_plan_literacy_vocabulary_criteria,
    load_lesson_plan_literacy_writing_criteria,
    load_lesson_plan_numeracy_criteria,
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

MaterialType = Literal[
    "storybook",
    "storybook_decodable",
    "storybook_picture_child",
    "storybook_picture_adult",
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

CRITERIA_LOADERS: dict[MaterialType, Callable[[], dict[str, Any]]] = {
    "storybook": load_storybook_criteria,
    "storybook_decodable": load_storybook_decodable_criteria,
    "storybook_picture_child": load_storybook_picture_child_criteria,
    "storybook_picture_adult": load_storybook_picture_adult_criteria,
    "textbook": load_textbook_criteria,
    "textbook_numeracy_independent_use": load_textbook_numeracy_independent_use_criteria,
    "textbook_numeracy_teacher_mediated": load_textbook_numeracy_teacher_mediated_criteria,
    "textbook_literacy_independent_use": load_textbook_literacy_independent_use_criteria,
    "textbook_literacy_teacher_mediated": load_textbook_literacy_teacher_mediated_criteria,
    "lesson_plan": load_lesson_plan_criteria,
    "lesson_plan_numeracy": load_lesson_plan_numeracy_criteria,
    "lesson_plan_literacy_phonics": load_lesson_plan_literacy_phonics_criteria,
    "lesson_plan_literacy_vocabulary": load_lesson_plan_literacy_vocabulary_criteria,
    "lesson_plan_literacy_grammar": load_lesson_plan_literacy_grammar_criteria,
    "lesson_plan_literacy_writing": load_lesson_plan_literacy_writing_criteria,
    "lesson_plan_literacy_reading_comprehension": load_lesson_plan_literacy_reading_comprehension_criteria,
    "lesson_plan_literacy_handwriting": load_lesson_plan_literacy_handwriting_criteria,
}


class SuitabilityRating(Enum):
    """Suitability rating based on final score."""

    HIGH_QUALITY = "High Quality"
    MODERATE_QUALITY = "Moderate Quality"
    LOW_CONTEXTUAL_FITNESS = "Low Contextual Fitness"


@dataclass
class SectionScore:
    """Score for a single section."""

    section_name: str
    score: float | None  # None if entirely N/A
    yes_count: int
    applicable_count: int
    na_count: int
    has_fail_condition: bool
    triggered_fail_conditions: list[str] = field(default_factory=list)


@dataclass
class BiasFactualIndicator:
    """Indicator for Bias or Factual Accuracy issues."""

    section_name: str
    has_issues: bool
    issues: list[dict] = field(default_factory=list)  # List of {criterion_id, severity, justification}


@dataclass
class EvaluationScores:
    """Complete scoring results for a single evaluation."""

    pdf_path: str
    model: str
    section_scores: dict[str, SectionScore]
    final_score: float | None  # None if no applicable sections
    suitability_rating: SuitabilityRating | None
    bias_indicator: BiasFactualIndicator | None
    factual_indicator: BiasFactualIndicator | None
    sections_included_in_final: list[str]
    sections_excluded_as_na: list[str]


# Sections to exclude from final score calculation (kept as separate indicators)
INDICATOR_SECTIONS = {"Bias", "Factual Accuracy"}
STORYBOOK_MATERIAL_TYPES = {
    "storybook",
    "storybook_decodable",
    "storybook_picture_child",
    "storybook_picture_adult",
}
LESSON_PLAN_MATERIAL_TYPES = {
    "lesson_plan",
    "lesson_plan_numeracy",
    "lesson_plan_literacy_phonics",
    "lesson_plan_literacy_vocabulary",
    "lesson_plan_literacy_grammar",
    "lesson_plan_literacy_writing",
    "lesson_plan_literacy_reading_comprehension",
    "lesson_plan_literacy_handwriting",
}
UPDATED_TEXTBOOK_MATERIAL_TYPES = {
    "textbook_numeracy_independent_use",
    "textbook_numeracy_teacher_mediated",
    "textbook_literacy_independent_use",
    "textbook_literacy_teacher_mediated",
}
ISSUE_FREE_INDICATOR_MATERIAL_TYPES = (
    STORYBOOK_MATERIAL_TYPES | LESSON_PLAN_MATERIAL_TYPES | UPDATED_TEXTBOOK_MATERIAL_TYPES
)


def get_suitability_rating(score: float) -> SuitabilityRating:
    """Convert a final score to a suitability rating.

    Args:
        score: Final score as a percentage (0-100).

    Returns:
        SuitabilityRating based on score thresholds.
    """
    if score >= 80:
        return SuitabilityRating.HIGH_QUALITY
    elif score >= 50:
        return SuitabilityRating.MODERATE_QUALITY
    else:
        return SuitabilityRating.LOW_CONTEXTUAL_FITNESS


def _build_criterion_type_lookup(
    criteria_loader: Callable[[], dict[str, Any]],
) -> dict[str, tuple[str, CriterionType]]:
    """Build a lookup from criterion_id to (section_name, criterion_type).

    Args:
        criteria_loader: Function that returns section definitions.

    Returns:
        Dictionary mapping criterion_id to (section_name, criterion_type).
    """
    lookup = {}
    sections = criteria_loader()
    for section_name, section in sections.items():
        for criterion in section.criteria:
            lookup[criterion.id] = (section_name, criterion.criterion_type)
    return lookup


def calculate_section_score(
    section_name: str,
    responses: list[dict],
    criterion_type_lookup: dict[str, tuple[str, CriterionType]],
) -> SectionScore:
    """Calculate the score for a single section.

    Args:
        section_name: Name of the section.
        responses: List of response dicts with criterion_id and response keys.
        criterion_type_lookup: Lookup from criterion_id to (section_name, criterion_type).

    Returns:
        SectionScore with calculated values.
    """
    yes_count = 0
    applicable_count = 0
    na_count = 0
    has_fail_condition = False
    triggered_fail_conditions = []

    for resp in responses:
        criterion_id = resp["criterion_id"]
        response = resp["response"]

        # Get criterion type from lookup
        if criterion_id not in criterion_type_lookup:
            # Skip unknown criteria
            continue

        _, criterion_type = criterion_type_lookup[criterion_id]

        # Handle N/A responses
        if response == "N/A":
            na_count += 1
            continue

        # Check fail conditions
        if criterion_type == CriterionType.FAIL_CONDITION:
            if response == "Yes":
                has_fail_condition = True
                triggered_fail_conditions.append(criterion_id)
            # Fail conditions don't count toward positive score
            continue

        # Positive criteria
        applicable_count += 1
        if response == "Yes":
            yes_count += 1

    # Calculate score
    if has_fail_condition:
        score = 0.0
    elif applicable_count == 0:
        score = None  # Entirely N/A
    else:
        score = (yes_count / applicable_count) * 100

    return SectionScore(
        section_name=section_name,
        score=score,
        yes_count=yes_count,
        applicable_count=applicable_count,
        na_count=na_count,
        has_fail_condition=has_fail_condition,
        triggered_fail_conditions=triggered_fail_conditions,
    )


def extract_bias_factual_indicator(
    section_name: str,
    responses: list[dict],
    issue_response: str = "Yes",
) -> BiasFactualIndicator:
    """Extract bias or factual accuracy indicator from responses.

    For legacy indicators, "Yes" means an issue was found. Updated storybook
    and lesson-plan indicators use issue-free wording, so "No" means an
    issue was found.

    Args:
        section_name: Either "Bias" or "Factual Accuracy".
        responses: List of response dicts.
        issue_response: Response value that means an issue was found.

    Returns:
        BiasFactualIndicator with issues found.
    """
    issues = []
    has_issues = False

    for resp in responses:
        if resp["response"] == issue_response:
            has_issues = True
            issue = {
                "criterion_id": resp["criterion_id"],
                "severity": resp.get("severity"),
                "justification": resp.get("justification", ""),
            }
            issues.append(issue)

    return BiasFactualIndicator(
        section_name=section_name,
        has_issues=has_issues,
        issues=issues,
    )


def calculate_scores_from_results(
    results: dict,
    resource_type: MaterialType = "storybook",
) -> EvaluationScores:
    """Calculate all scores from raw evaluation results.

    Args:
        results: Raw evaluation results dict with sections key.
        resource_type: Material type to load correct criteria.

    Returns:
        EvaluationScores with all calculated values.
    """
    criteria_loader = CRITERIA_LOADERS[resource_type]

    criterion_type_lookup = _build_criterion_type_lookup(criteria_loader)

    section_scores = {}
    bias_indicator = None
    factual_indicator = None
    sections_included = []
    sections_excluded_na = []

    sections_data = results.get("sections", {})
    indicator_issue_response = "No" if resource_type in ISSUE_FREE_INDICATOR_MATERIAL_TYPES else "Yes"

    for section_name, responses in sections_data.items():
        if section_name == "Bias":
            bias_indicator = extract_bias_factual_indicator(
                section_name,
                responses,
                issue_response=indicator_issue_response,
            )
        elif section_name == "Factual Accuracy":
            factual_indicator = extract_bias_factual_indicator(
                section_name,
                responses,
                issue_response=indicator_issue_response,
            )
        else:
            # Calculate pedagogical section score
            section_score = calculate_section_score(section_name, responses, criterion_type_lookup)
            section_scores[section_name] = section_score

            # Track which sections are included in final score
            if section_score.score is not None:
                sections_included.append(section_name)
            else:
                sections_excluded_na.append(section_name)

    # Calculate final score (mean of applicable section scores)
    applicable_scores = [s.score for s in section_scores.values() if s.score is not None]

    if applicable_scores:
        final_score = sum(applicable_scores) / len(applicable_scores)
        suitability_rating = get_suitability_rating(final_score)
    else:
        final_score = None
        suitability_rating = None

    return EvaluationScores(
        pdf_path=results.get("pdf_path", ""),
        model=results.get("model", ""),
        section_scores=section_scores,
        final_score=final_score,
        suitability_rating=suitability_rating,
        bias_indicator=bias_indicator,
        factual_indicator=factual_indicator,
        sections_included_in_final=sections_included,
        sections_excluded_as_na=sections_excluded_na,
    )


def load_and_calculate_scores(
    json_path: Path | str,
    resource_type: MaterialType = "storybook",
) -> EvaluationScores:
    """Load results from JSON and calculate scores.

    Args:
        json_path: Path to the JSON results file.
        resource_type: Material type.

    Returns:
        EvaluationScores with all calculated values.
    """
    with open(json_path, encoding="utf-8") as f:
        results = json.load(f)

    return calculate_scores_from_results(results, resource_type)


def format_scores_report(scores: EvaluationScores) -> str:
    """Format scores as a human-readable report.

    Args:
        scores: Calculated evaluation scores.

    Returns:
        Formatted string report.
    """
    lines = []
    lines.append(f"Evaluation Report: {Path(scores.pdf_path).stem}")
    lines.append(f"Model: {scores.model}")
    lines.append("=" * 60)

    # Section scores
    lines.append("\nSection Scores:")
    lines.append("-" * 40)
    for section_name, section_score in scores.section_scores.items():
        if section_score.score is not None:
            score_str = f"{section_score.score:.1f}%"
            detail = f"({section_score.yes_count}/{section_score.applicable_count} positive criteria)"
        else:
            score_str = "N/A"
            detail = "(entirely N/A)"

        if section_score.has_fail_condition:
            score_str = "0% (FAIL)"
            detail += f" - Failed: {', '.join(section_score.triggered_fail_conditions)}"

        if section_score.na_count > 0 and section_score.score is not None:
            detail += f" [{section_score.na_count} N/A excluded]"

        lines.append(f"  {section_name}: {score_str}")
        lines.append(f"    {detail}")

    # Final score
    lines.append("\n" + "=" * 60)
    if scores.final_score is not None:
        lines.append(f"FINAL SCORE: {scores.final_score:.1f}%")
        lines.append(f"Rating: {scores.suitability_rating.value}")
    else:
        lines.append("FINAL SCORE: N/A (no applicable sections)")

    lines.append(f"Sections in final: {', '.join(scores.sections_included_in_final)}")
    if scores.sections_excluded_as_na:
        lines.append(f"Sections excluded (N/A): {', '.join(scores.sections_excluded_as_na)}")

    # Bias and Factual Accuracy indicators
    lines.append("\n" + "=" * 60)
    lines.append("Bias & Factual Accuracy Indicators (separate from main score):")
    lines.append("-" * 40)

    if scores.bias_indicator:
        if scores.bias_indicator.has_issues:
            lines.append("  Bias: ISSUES FOUND")
            for issue in scores.bias_indicator.issues:
                sev = issue["severity"] or "unspecified severity"
                lines.append(f"    - {issue['criterion_id']} ({sev})")
                if issue["justification"]:
                    # Truncate long justifications
                    just = issue["justification"][:200]
                    if len(issue["justification"]) > 200:
                        just += "..."
                    lines.append(f"      {just}")
        else:
            lines.append("  Bias: No issues found")
    else:
        lines.append("  Bias: Not evaluated")

    if scores.factual_indicator:
        if scores.factual_indicator.has_issues:
            lines.append("  Factual Accuracy: ISSUES FOUND")
            for issue in scores.factual_indicator.issues:
                sev = issue["severity"] or "unspecified severity"
                lines.append(f"    - {issue['criterion_id']} ({sev})")
                if issue["justification"]:
                    just = issue["justification"][:200]
                    if len(issue["justification"]) > 200:
                        just += "..."
                    lines.append(f"      {just}")
        else:
            lines.append("  Factual Accuracy: No issues found")
    else:
        lines.append("  Factual Accuracy: Not evaluated")

    return "\n".join(lines)


def scores_to_dict(scores: EvaluationScores) -> dict:
    """Convert EvaluationScores to a serializable dictionary.

    Args:
        scores: Calculated evaluation scores.

    Returns:
        Dictionary representation suitable for JSON serialization.
    """
    section_scores_dict = {}
    for name, section in scores.section_scores.items():
        section_scores_dict[name] = {
            "score": section.score,
            "yes_count": section.yes_count,
            "applicable_count": section.applicable_count,
            "na_count": section.na_count,
            "has_fail_condition": section.has_fail_condition,
            "triggered_fail_conditions": section.triggered_fail_conditions,
        }

    result = {
        "pdf_path": scores.pdf_path,
        "model": scores.model,
        "section_scores": section_scores_dict,
        "final_score": scores.final_score,
        "suitability_rating": scores.suitability_rating.value if scores.suitability_rating else None,
        "sections_included_in_final": scores.sections_included_in_final,
        "sections_excluded_as_na": scores.sections_excluded_as_na,
    }

    if scores.bias_indicator:
        result["bias_indicator"] = {
            "has_issues": scores.bias_indicator.has_issues,
            "issues": scores.bias_indicator.issues,
        }

    if scores.factual_indicator:
        result["factual_indicator"] = {
            "has_issues": scores.factual_indicator.has_issues,
            "issues": scores.factual_indicator.issues,
        }

    return result


def batch_calculate_scores(
    json_paths: list[Path | str],
    resource_type: Literal["storybook", "textbook"] = "storybook",
) -> list[EvaluationScores]:
    """Calculate scores for multiple result files.

    Args:
        json_paths: List of paths to JSON result files.
        resource_type: Either "storybook" or "textbook".

    Returns:
        List of EvaluationScores objects.
    """
    results = []
    for path in json_paths:
        try:
            scores = load_and_calculate_scores(path, resource_type)
            results.append(scores)
        except Exception as e:
            print(f"Error processing {path}: {e}")
    return results


def batch_scores_to_dataframe(scores_list: list[EvaluationScores]):
    """Convert a list of scores to a pandas DataFrame.

    Args:
        scores_list: List of EvaluationScores objects.

    Returns:
        pandas DataFrame with one row per evaluation.

    Raises:
        ImportError: If pandas is not installed.
    """
    try:
        import pandas as pd
    except ImportError:
        raise ImportError("pandas is required for DataFrame output")

    rows = []
    for scores in scores_list:
        row = {
            "pdf_path": scores.pdf_path,
            "pdf_name": Path(scores.pdf_path).stem if scores.pdf_path else "",
            "model": scores.model,
            "final_score": scores.final_score,
            "suitability_rating": scores.suitability_rating.value if scores.suitability_rating else None,
        }

        # Add section scores
        for section_name, section_score in scores.section_scores.items():
            col_name = section_name.lower().replace(" ", "_").replace("and_", "")
            row[f"{col_name}_score"] = section_score.score
            row[f"{col_name}_fail"] = section_score.has_fail_condition

        # Add bias/factual indicators
        if scores.bias_indicator:
            row["has_bias_issues"] = scores.bias_indicator.has_issues
            row["bias_issue_count"] = len(scores.bias_indicator.issues)
        else:
            row["has_bias_issues"] = None
            row["bias_issue_count"] = None

        if scores.factual_indicator:
            row["has_factual_issues"] = scores.factual_indicator.has_issues
            row["factual_issue_count"] = len(scores.factual_indicator.issues)
            # Count by severity
            minor = sum(1 for i in scores.factual_indicator.issues if i.get("severity") == "Minor")
            major = sum(1 for i in scores.factual_indicator.issues if i.get("severity") == "Major")
            row["factual_minor_count"] = minor
            row["factual_major_count"] = major
        else:
            row["has_factual_issues"] = None
            row["factual_issue_count"] = None
            row["factual_minor_count"] = None
            row["factual_major_count"] = None

        rows.append(row)

    return pd.DataFrame(rows)


def calculate_scores_from_df(df):
    """Calculate aggregated scores from a long-format DataFrame.

    This performs the same scoring logic as the JSON-based pipeline but operates
    on a DataFrame, making it suitable for both human and LLM data.

    Args:
        df: DataFrame with columns:
            - book_name (str): book identifier
            - model (str): rater/model name (e.g. "Human A")
            - section (str): section name
            - response (str): "Yes", "No", "N/A", or NaN/None
            - criterion_type (str): "Positive" or "Fail"
            - severity (str, optional): "Minor", "Major", or NaN
            - material_type (str, optional): used to identify issue-free
              indicators where "No" means an issue was found

    Returns:
        Wide-format pandas DataFrame with one row per (book_name, model),
        matching the schema of ``batch_scores_to_dataframe()``.
    """
    import pandas as pd

    df = df.copy()
    # Normalize NaN/None responses to "N/A"
    df["response"] = df["response"].fillna("N/A")
    # Normalize severity if present
    if "severity" not in df.columns:
        df["severity"] = pd.NA

    rows = []
    for (book_name, model), group in df.groupby(["book_name", "model"]):
        row = {"book_name": book_name, "model": model}
        section_scores = {}
        material_type = (
            str(group["material_type"].dropna().iloc[0]) if "material_type" in group.columns else ""
        )
        indicator_issue_response = "No" if material_type in ISSUE_FREE_INDICATOR_MATERIAL_TYPES else "Yes"

        for section, sec_df in group.groupby("section"):
            if section in INDICATOR_SECTIONS:
                # Bias / Factual Accuracy indicator
                # Use hardcoded column names to match batch_scores_to_dataframe()
                issues = sec_df[sec_df["response"] == indicator_issue_response]
                has_issues = len(issues) > 0
                issue_count = len(issues)
                if section == "Bias":
                    row["has_bias_issues"] = has_issues
                    row["bias_issue_count"] = issue_count
                elif section == "Factual Accuracy":
                    row["has_factual_issues"] = has_issues
                    row["factual_issue_count"] = issue_count
                    row["factual_minor_count"] = (
                        int((issues["severity"] == "Minor").sum()) if has_issues else 0
                    )
                    row["factual_major_count"] = (
                        int((issues["severity"] == "Major").sum()) if has_issues else 0
                    )
            else:
                # Pedagogical section
                slug = section.lower().replace(" ", "_").replace("and_", "")
                yes_count = 0
                applicable_count = 0
                has_fail = False

                for _, r in sec_df.iterrows():
                    resp = r["response"]
                    ctype = r["criterion_type"]
                    if resp == "N/A":
                        continue
                    if ctype == "Fail":
                        if resp == "Yes":
                            has_fail = True
                        continue
                    # Positive criterion
                    applicable_count += 1
                    if resp == "Yes":
                        yes_count += 1

                if has_fail:
                    score = 0.0
                elif applicable_count == 0:
                    score = None
                else:
                    score = (yes_count / applicable_count) * 100

                row[f"{slug}_score"] = score
                row[f"{slug}_fail"] = has_fail
                section_scores[section] = score

        # Final score = mean of non-None pedagogical section scores
        valid_scores = [s for s in section_scores.values() if s is not None]
        if valid_scores:
            final_score = sum(valid_scores) / len(valid_scores)
            row["final_score"] = final_score
            row["suitability_rating"] = get_suitability_rating(final_score).value
        else:
            row["final_score"] = None
            row["suitability_rating"] = None

        # Fill missing indicator columns with defaults
        row.setdefault("has_bias_issues", None)
        row.setdefault("bias_issue_count", None)
        row.setdefault("has_factual_issues", None)
        row.setdefault("factual_issue_count", None)
        row.setdefault("factual_minor_count", None)
        row.setdefault("factual_major_count", None)

        rows.append(row)

    return pd.DataFrame(rows)


if __name__ == "__main__":
    # Test with sample files
    import sys
    from pathlib import Path

    if len(sys.argv) > 1:
        json_path = sys.argv[1]
        resource_type = sys.argv[2] if len(sys.argv) > 2 else "storybook"
    else:
        # Default test file
        json_path = "data/storybook_results/Too Small_section_header.json"
        resource_type = "storybook"

    if Path(json_path).exists():
        scores = load_and_calculate_scores(json_path, resource_type)
        print(format_scores_report(scores))
        print("\n" + "=" * 60)
        print("JSON representation:")
        print(json.dumps(scores_to_dict(scores), indent=2))
    else:
        print(f"File not found: {json_path}")
