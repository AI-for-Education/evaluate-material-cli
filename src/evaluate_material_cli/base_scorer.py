"""Base scoring module with shared code for rubric-based resource evaluation.

This module contains common functionality used by rubric-based resource types,
including:
- LLM caller setup for multiple providers
- Response model generation
- Section-based batched evaluation

The module uses fdllm for multi-provider LLM support with native PDF processing.
"""

import json
import logging
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, as_completed
from enum import Enum
from pathlib import Path
from typing import Annotated, Any, Literal

from fdllm.helpers import get_caller
from fdllm.llmtypes import LLMCaller, LLMDocument, LLMMessage
from fdllm.sysutils import register_models
from pydantic import BaseModel, StringConstraints, ValidationError, create_model

from ._resources import RESOURCE_ROOT
from .batch import get_batching_caller
from .criteria import (
    CRITERIA_LOADERS,
    INDICATOR_SECTIONS,
    ISSUE_FREE_INDICATOR_MATERIAL_TYPES,
    LEGACY_MATERIAL_TYPES,
    LESSON_PLAN_MATERIAL_TYPES,
    SELECTED_COUNTRY_CONTEXT_TYPES,
    MaterialType,
)

logger = logging.getLogger(__name__)

COUNTRY_CONTEXT_REQUIRED_SECTIONS = {
    "Cultural Relevance and Representation",
    "Cultural Relevancy",
    "Topical Relevancy",
}

COUNTRY_CONTEXT_VISUAL_AID_CRITERIA = {"visual_aids_3", "visual_aids_fail_2"}

RESOURCE_CONTEXTS: dict[MaterialType, tuple[str, str]] = {
    "storybook": (
        "a reading book for use in LMIC early literacy education",
        "reading book PDF",
    ),
    "storybook_decodable": (
        "a decodable reading book for use in LMIC early literacy education",
        "reading book PDF",
    ),
    "storybook_picture_child": (
        "a picture book for children to read in LMIC early literacy education",
        "reading book PDF",
    ),
    "storybook_picture_adult": (
        "a picture book for adults to read aloud in LMIC early literacy education",
        "reading book PDF",
    ),
    "storybook_informational_child": (
        "an informational reading book for children to read in LMIC early literacy education",
        "reading book PDF",
    ),
    "storybook_informational_adult": (
        "an informational reading book for adults to read aloud in LMIC early literacy education",
        "reading book PDF",
    ),
    "textbook": (
        "a textbook for use in LMIC early literacy education (Grade 1-3)",
        "textbook PDF",
    ),
    "textbook_numeracy_independent_use": (
        "a numeracy textbook for independent student use in LMIC foundational learning classrooms",
        "textbook PDF",
    ),
    "textbook_numeracy_teacher_mediated": (
        "a numeracy textbook for teacher-mediated use in LMIC foundational learning classrooms",
        "textbook PDF",
    ),
    "textbook_literacy_independent_use": (
        "a literacy textbook for independent student use in LMIC foundational learning classrooms",
        "textbook PDF",
    ),
    "textbook_literacy_teacher_mediated": (
        "a literacy textbook for teacher-mediated use in LMIC foundational learning classrooms",
        "textbook PDF",
    ),
    **dict.fromkeys(
        LESSON_PLAN_MATERIAL_TYPES,
        ("a lesson plan for use in LMIC foundational learning classrooms", "lesson plan PDF"),
    ),
}

GATING_CONTEXTS: dict[MaterialType, tuple[str, str]] = {
    material_type: (context, doc_type.removesuffix(" PDF"))
    for material_type, (context, doc_type) in RESOURCE_CONTEXTS.items()
}
# The legacy textbook country gate uses the broader education context.
GATING_CONTEXTS["textbook"] = ("a textbook for use in LMIC early literacy education", "textbook")

# Register custom models from the project's custom_models.yaml
_CUSTOM_MODELS_PATH = RESOURCE_ROOT / "custom_models.yaml"
if _CUSTOM_MODELS_PATH.exists():
    register_models(_CUSTOM_MODELS_PATH)


def _call_and_parse(
    caller: LLMCaller,
    messages: list[LLMMessage],
    response_schema: type[BaseModel],
    max_tokens: int,
    context_label: str,
    max_retries: int = 2,
) -> dict:
    """Call the LLM and parse the JSON response, with retries.

    fdllm already retries rate-limit and connection errors internally.
    This adds retries for JSON parsing failures, responses that do not match
    ``response_schema`` (e.g. a missing criterion or empty justification),
    context-window errors, and other response-level issues.

    Args:
        caller: Configured LLMCaller.
        messages: Messages to send.
        response_schema: Pydantic model for structured output.
        max_tokens: Max tokens for the response.
        context_label: Label for log messages (e.g. section name).
        max_retries: Number of retries after the initial attempt (default 2).

    Returns:
        Parsed dict from the JSON response, validated against ``response_schema``.

    Raises:
        The last exception if all retries are exhausted.
    """
    last_exc: Exception | None = None

    for attempt in range(1 + max_retries):
        try:
            response = caller.call(messages, response_schema=response_schema, max_tokens=max_tokens)
            data = json.loads(response.Message)
            # Providers do not all enforce schema constraints (e.g. minLength), so
            # validate here to retry instead of failing the whole section afterwards.
            response_schema.model_validate(data)
            return data
        except json.JSONDecodeError as exc:
            last_exc = exc
            logger.warning(
                "%s: JSON parse error on attempt %d/%d: %s",
                context_label,
                attempt + 1,
                1 + max_retries,
                exc,
            )
        except ValidationError as exc:
            last_exc = exc
            logger.warning(
                "%s: response failed schema validation on attempt %d/%d: %s",
                context_label,
                attempt + 1,
                1 + max_retries,
                exc,
            )
        except Exception as exc:
            last_exc = exc
            logger.warning(
                "%s: API call error on attempt %d/%d: %s: %s",
                context_label,
                attempt + 1,
                1 + max_retries,
                type(exc).__name__,
                exc,
            )

        if attempt < max_retries:
            backoff = 2 ** (attempt + 1)
            logger.info("%s: retrying in %ds…", context_label, backoff)
            time.sleep(backoff)

    raise last_exc  # type: ignore[misc]


class BinaryResponse(Enum):
    """Possible responses for binary criteria."""

    YES = "Yes"
    NO = "No"
    NA = "N/A"


Justification = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class CriterionResult(BaseModel):
    """Result of evaluating a single criterion."""

    criterion_id: str
    response: Literal["Yes", "No", "N/A"]
    justification: Justification


class BiasFactualResult(BaseModel):
    """Result of evaluating a bias or factual accuracy criterion."""

    criterion_id: str
    response: Literal["Yes", "No"]
    justification: Justification
    severity: Literal["Minor", "Major"] | None = None


class CriterionResponseWithJustification(BaseModel):
    """Response schema for a single criterion requiring justification."""

    response: Literal["Yes", "No"]
    justification: Justification


class CriterionResponseWithJustificationAndNA(CriterionResponseWithJustification):
    """Response and explanation for a criterion that permits N/A."""

    response: Literal["Yes", "No", "N/A"]


class CriterionResponseWithJustificationAndSeverity(CriterionResponseWithJustification):
    """Response schema for a criterion that also requires an issue severity."""

    severity: Literal["Minor", "Major"] | None


_MAX_SCHEMA_NAME_LENGTH = 64  # OpenAI's limit on response_format.json_schema.name


def _section_response_model_name(section_name: str) -> str:
    """Build a schema name for a section that is a valid identifier within provider limits.

    The model name is sent as the structured-output schema name, which OpenAI restricts to
    64 characters matching ^[a-zA-Z0-9_-]+$.
    """
    suffix = "Response"
    base = section_name.replace("and", "And")
    base = "".join(ch for ch in base if ch.isascii() and (ch.isalnum() or ch == "_"))
    base = base[: _MAX_SCHEMA_NAME_LENGTH - len(suffix)]
    return (base or "Section") + suffix


def create_section_response_model(
    section_name: str,
    criteria: list,
) -> type[BaseModel]:
    """Dynamically create a Pydantic model for a section's response schema.

    Each criterion ID becomes a field containing its answer and justification.

    Args:
        section_name: Name of the section (used for model naming).
        criteria: List of Criterion objects with 'id' and 'allows_na' attributes.

    Returns:
        A dynamically created Pydantic model class.
    """
    fields: dict[str, Any] = {}
    for criterion in criteria:
        field_type = (
            CriterionResponseWithJustificationAndNA
            if criterion.allows_na
            else CriterionResponseWithJustification
        )
        fields[criterion.id] = (field_type, ...)

    return create_model(_section_response_model_name(section_name), **fields)


def create_section_response_model_with_justification(
    section_name: str,
    criteria: list,
    *,
    requires_severity: bool = False,
) -> type[BaseModel]:
    """Dynamically create a Pydantic model for sections requiring justification.

    Each criterion ID becomes a field containing response and justification,
    with optional severity when required by the rubric.

    Args:
        section_name: Name of the section (used for model naming).
        criteria: List of Criterion objects with 'id' attribute.

    Returns:
        A dynamically created Pydantic model class.
    """
    response_type = (
        CriterionResponseWithJustificationAndSeverity
        if requires_severity
        else CriterionResponseWithJustification
    )
    fields: dict[str, Any] = {}
    for criterion in criteria:
        fields[criterion.id] = (response_type, ...)

    return create_model(_section_response_model_name(section_name), **fields)


def _indicator_issue_response(resource_type: MaterialType, section_name: str) -> Literal["Yes", "No"]:
    """Return the response value that means an issue was found for an indicator section."""
    if section_name in INDICATOR_SECTIONS and resource_type in ISSUE_FREE_INDICATOR_MATERIAL_TYPES:
        return "No"
    return "Yes"


def build_section_prompt(
    section_name: str,
    criteria: list,
    resource_type: MaterialType = "storybook",
    section_preface: str | None = None,
    requires_justification: bool = False,
    requires_severity: bool = False,
    document_context: str | None = None,
) -> str:
    """Build the prompt text for a section without making an API call.

    Useful for testing and verification of prompt construction.

    Args:
        section_name: Name of the section being evaluated.
        criteria: List of criteria to evaluate.
        resource_type: Material type for prompt customization.
        section_preface: Optional rich context/scoring guide to include before questions.
        requires_justification: Selects the indicator format; every criterion requires justification.
        requires_severity: If True, require Minor/Major severity when an issue is found.
        document_context: Optional context about the document (e.g., chunk info).
            Prepended to the prompt when provided.

    Returns:
        The complete prompt text that would be sent to the API.
    """
    # Build the prompt with all criteria
    criteria_text = "\n".join(f"{i + 1}. [{c.id}] {c.question}" for i, c in enumerate(criteria))

    # Build preface section if provided
    preface_section = ""
    if section_preface:
        preface_section = f"""## Scoring Guide

{section_preface}

---

"""

    response_instruction = 'Respond with "Yes" or "No"'
    if not requires_justification and any(c.allows_na for c in criteria):
        response_instruction += ', or "N/A" only for criteria whose response schema permits it'
    issue_response = _indicator_issue_response(resource_type, section_name)
    clean_response = "No" if issue_response == "Yes" else "Yes"
    severity_instruction = (
        f'\n- If "{issue_response}", specify whether this is a "Minor" or "Major" issue'
        if requires_severity
        else ""
    )
    response_fields = (
        f'"response", "justification", and "severity" (null if response is {clean_response})'
        if requires_severity
        else '"response" and "justification"'
    )
    response_instruction = f"""For each criterion:
- {response_instruction}
- Provide a brief justification for your selection{severity_instruction}

Respond with a JSON object where each key is the criterion ID and the value is an object \
containing {response_fields}."""

    context, doc_type = RESOURCE_CONTEXTS[resource_type]

    # Build document context section if provided
    document_context_section = ""
    if document_context:
        document_context_section = f"""{document_context}

"""

    prompt = f"""{document_context_section}You are evaluating {context}.

Review the {doc_type} provided and answer ALL of the following questions for the section "{section_name}".

{preface_section}{criteria_text}

{response_instruction}"""

    return prompt


def evaluate_section_batched(
    caller: LLMCaller,
    pdf_path: Path | str,
    section_name: str,
    criteria: list,
    resource_type: MaterialType = "storybook",
    section_preface: str | None = None,
    requires_justification: bool = False,
    requires_severity: bool = False,
    document_context: str | None = None,
) -> list[CriterionResult] | list[BiasFactualResult]:
    """Evaluate all criteria in a section with a single API call.

    Args:
        caller: Configured LLMCaller.
        pdf_path: Path to the PDF file.
        section_name: Name of the section being evaluated.
        criteria: List of criteria to evaluate.
        resource_type: Material type for prompt customization.
        section_preface: Optional rich context/scoring guide to include before questions.
        requires_justification: If True, use the indicator result format. Every result has justification.
        requires_severity: If True, also request Minor/Major severity for issues.
        document_context: Optional context about the document (e.g., chunk info).
            Prepended to the prompt when provided.

    Returns:
        List of CriterionResult or BiasFactualResult objects for each criterion.
    """
    # Build prompt
    prompt = build_section_prompt(
        section_name=section_name,
        criteria=criteria,
        resource_type=resource_type,
        section_preface=section_preface,
        requires_justification=requires_justification,
        requires_severity=requires_severity,
        document_context=document_context,
    )

    # Create the message with PDF document
    message = LLMMessage(
        Role="user",
        Message=prompt,
        Documents=[LLMDocument(Path=Path(pdf_path))],
    )

    # Create dynamic response model for this section
    if requires_justification:
        response_model = create_section_response_model_with_justification(
            section_name,
            criteria,
            requires_severity=requires_severity,
        )
    else:
        response_model = create_section_response_model(section_name, criteria)

    # Make the API call using fdllm and parse JSON (with retries)
    result_data = _call_and_parse(
        caller,
        [message],
        response_schema=response_model,
        max_tokens=8192,
        context_label=f"section '{section_name}'",
    )

    validated_response = response_model.model_validate(result_data)

    # Convert to list of results
    results: list[CriterionResult] | list[BiasFactualResult] = []
    for criterion in criteria:
        criterion_id = criterion.id
        criterion_data = getattr(validated_response, criterion_id).model_dump()
        if requires_justification:
            results.append(
                BiasFactualResult(
                    criterion_id=criterion_id,
                    response=criterion_data["response"],
                    justification=criterion_data["justification"],
                    severity=criterion_data.get("severity"),
                )
            )
        else:
            results.append(
                CriterionResult(
                    criterion_id=criterion_id,
                    response=criterion_data["response"],
                    justification=criterion_data["justification"],
                )
            )

    return results


class GatingQuestionResult(BaseModel):
    """Result of a gating question for a section."""

    country_context_known: Literal["Yes", "No"]
    country_context: str | None = None


def evaluate_gating(
    caller: LLMCaller,
    pdf_path: Path | str,
    resource_type: MaterialType,
    gating_question: str,
) -> GatingQuestionResult:
    """Evaluate a gating question for a section.

    Args:
        caller: Configured LLMCaller.
        pdf_path: Path to the PDF file.
        resource_type: Material type.
        gating_question: The gating question text from the criteria data.

    Returns:
        GatingQuestionResult indicating whether to proceed with the section.
    """
    context, doc_type = GATING_CONTEXTS[resource_type]

    prompt = f"""You are evaluating {context}.

Review the {doc_type} PDF provided, paying attention to the {doc_type} name, publisher information,
copyright page, and any small print.

Question: {gating_question}

If Yes, also identify what country/region context is indicated.

Respond in JSON format:
{{"country_context_known": "Yes" or "No", "country_context": "the country/region or null"}}"""

    message = LLMMessage(
        Role="user",
        Message=prompt,
        Documents=[LLMDocument(Path=Path(pdf_path))],
    )

    result_data = _call_and_parse(
        caller,
        [message],
        response_schema=GatingQuestionResult,
        max_tokens=4096,
        context_label=f"gating '{gating_question[:50]}'",
    )
    return GatingQuestionResult(**result_data)


def _make_na_results(section, justification: str) -> list[dict]:
    """Create N/A results for all criteria in a section."""
    return [
        CriterionResult(criterion_id=criterion.id, response="N/A", justification=justification).model_dump()
        for criterion in section.criteria
    ]


def _make_country_context_document_context(
    country_context: str | None,
    document_context: str | None,
) -> str | None:
    """Combine caller-supplied document context with selected country context."""
    parts = []
    if country_context:
        parts.append(f"Selected country context: {country_context}")
    if document_context:
        parts.append(document_context)
    return "\n\n".join(parts) if parts else None


def _evaluate_one_section(
    caller: LLMCaller,
    pdf_path: Path | str,
    section_name: str,
    section: Any,
    resource_type: MaterialType,
    document_context: str | None,
    country_context: str | None,
) -> tuple[str, list[dict], dict | None, bool]:
    """Evaluate a single section (gating + criteria).

    Returns:
        (section_name, results_list, gating_dict_or_none, is_failed)
    """
    gating_dict = None
    has_country_context = bool(country_context)
    uses_selected_country_context = resource_type in SELECTED_COUNTRY_CONTEXT_TYPES

    if (
        uses_selected_country_context
        and not has_country_context
        and section_name in COUNTRY_CONTEXT_REQUIRED_SECTIONS
    ):
        return (
            section_name,
            _make_na_results(section, "No country context was provided for this country-dependent check."),
            None,
            False,
        )

    # Handle gating if present
    gating_question = section.gating_question
    if gating_question:
        try:
            gating_result = evaluate_gating(caller, pdf_path, resource_type, gating_question)
        except Exception:
            logger.exception("Section '%s': gating evaluation failed after retries", section_name)
            return (
                section_name,
                _make_na_results(
                    section, "The country-context check failed, so this criterion could not be assessed."
                ),
                None,
                True,
            )
        gating_dict = gating_result.model_dump()
        if gating_result.country_context_known == "No":
            return (
                section_name,
                _make_na_results(section, "The country context could not be identified from the document."),
                gating_dict,
                False,
            )

    # Evaluate the section
    try:
        criteria = section.criteria
        forced_na_criteria = set()
        if uses_selected_country_context and not has_country_context and section_name == "Use of Visual Aids":
            forced_na_criteria = COUNTRY_CONTEXT_VISUAL_AID_CRITERIA
            criteria = [c for c in section.criteria if c.id not in forced_na_criteria]

        criterion_results = evaluate_section_batched(
            caller,
            pdf_path,
            section_name,
            criteria,
            resource_type=resource_type,
            section_preface=section.section_preface,
            requires_justification=section.requires_justification,
            requires_severity=section.requires_severity,
            document_context=document_context,
        )
        result_by_id = {r.criterion_id: r.model_dump() for r in criterion_results}
        section_results = [
            (
                CriterionResult(
                    criterion_id=criterion.id,
                    response="N/A",
                    justification="No country context was provided for this country-dependent check.",
                ).model_dump()
                if criterion.id in forced_na_criteria
                else result_by_id[criterion.id]
            )
            for criterion in section.criteria
        ]
        return (section_name, section_results, gating_dict, False)
    except Exception:
        logger.exception("Section '%s': evaluation failed after retries", section_name)
        return (
            section_name,
            _make_na_results(
                section, "The section evaluation failed, so this criterion could not be assessed."
            ),
            gating_dict,
            True,
        )


def evaluate_resource(
    pdf_path: Path | str,
    *,
    resource_type: MaterialType,
    criteria_loader: Callable[[], dict],
    model_name: str = "gemini-2.5-flash",
    verbose: bool = True,
    document_context: str | None = None,
    country_context: str | None = None,
    on_section_complete: Callable[[str, int, int], None] | None = None,
    batch: bool = False,
) -> dict:
    """Evaluate a resource against all criteria.

    Gating logic is data-driven: any section with a non-null ``gating_question``
    in the criteria data will be gated. If the gating answer is "No", the
    section's criteria are all marked N/A.

    Args:
        pdf_path: Path to the PDF file.
        resource_type: Material type.
        criteria_loader: Callable that returns the criteria dict for this resource type.
        model_name: Model to use.
        verbose: If True, print progress updates.
        document_context: Optional context about the document.
        country_context: Optional selected country context for updated rubrics.
        on_section_complete: Optional callback after each section completes.
        batch: If True, send requests through the provider's batch API (cheaper, slower).
            Concurrent evaluations of the same model share batches.

    Returns:
        Dictionary with all criterion results, organized by section.
    """
    caller = get_batching_caller(model_name) if batch else get_caller(model_name)
    sections = criteria_loader()
    country_context = (country_context or "").strip() or None
    prompt_country_context = country_context if resource_type in SELECTED_COUNTRY_CONTEXT_TYPES else None
    prompt_document_context = _make_country_context_document_context(prompt_country_context, document_context)

    results: dict[str, Any] = {
        "pdf_path": str(pdf_path),
        "model": model_name,
        "mode": "batched_with_preface",
        "sections": {},
        "gating": {},
        "failed_sections": [],
    }

    if resource_type not in LEGACY_MATERIAL_TYPES:
        results["country_context"] = prompt_country_context

    total_sections = len(sections)

    # Submit all sections to thread pool
    completed_count = 0
    with ThreadPoolExecutor() as executor:
        futures = {
            executor.submit(
                _evaluate_one_section,
                caller,
                pdf_path,
                name,
                section,
                resource_type,
                prompt_document_context,
                country_context,
            ): name
            for name, section in sections.items()
        }

        for future in as_completed(futures):
            section_name, section_results, gating_dict, is_failed = future.result()
            results["sections"][section_name] = section_results

            if gating_dict is not None:
                results["gating"][section_name] = gating_dict

            if is_failed:
                results["failed_sections"].append(section_name)

            completed_count += 1

            if verbose:
                if is_failed:
                    print(
                        f"  [{completed_count}/{total_sections}] {section_name}: failed, marking N/A",
                        flush=True,
                    )
                elif gating_dict and gating_dict.get("country_context_known") == "No":
                    print(
                        f"  [{completed_count}/{total_sections}] {section_name}: skipped (N/A)",
                        flush=True,
                    )
                else:
                    yes_count = sum(1 for r in section_results if r["response"] == "Yes")
                    print(
                        f"  [{completed_count}/{total_sections}] {section_name}: "
                        f"{yes_count}/{len(section_results)} Yes",
                        flush=True,
                    )

            if on_section_complete:
                on_section_complete(section_name, completed_count, total_sections)

    return results


MATERIAL_CONFIGS: dict[str, dict[str, Any]] = {
    material_type: {"resource_type": material_type, "criteria_loader": loader}
    for material_type, loader in CRITERIA_LOADERS.items()
}
