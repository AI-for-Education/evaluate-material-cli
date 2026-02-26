"""Base scoring module with shared code for storybook and textbook evaluation.

This module contains common functionality used by both storybook_scorer and
textbook_scorer modules, including:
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
from typing import Any, Literal

from fdllm.helpers import get_caller
from fdllm.llmtypes import LLMCaller, LLMDocument, LLMMessage
from fdllm.sysutils import register_models
from pydantic import BaseModel, create_model

logger = logging.getLogger(__name__)

# Register custom models from the project's custom_models.yaml
_CUSTOM_MODELS_PATH = Path(__file__).parent.parent.parent / "custom_models.yaml"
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
    This adds retries for JSON parsing failures, context-window errors,
    and other response-level issues.

    Args:
        caller: Configured LLMCaller.
        messages: Messages to send.
        response_schema: Pydantic model for structured output.
        max_tokens: Max tokens for the response.
        context_label: Label for log messages (e.g. section name).
        max_retries: Number of retries after the initial attempt (default 2).

    Returns:
        Parsed dict from the JSON response.

    Raises:
        The last exception if all retries are exhausted.
    """
    last_exc: Exception | None = None

    for attempt in range(1 + max_retries):
        try:
            response = caller.call(messages, response_schema=response_schema, max_tokens=max_tokens)
            return json.loads(response.Message)
        except json.JSONDecodeError as exc:
            last_exc = exc
            logger.warning(
                "%s: JSON parse error on attempt %d/%d: %s",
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


class CriterionResult(BaseModel):
    """Result of evaluating a single criterion."""

    criterion_id: str
    response: Literal["Yes", "No", "N/A"]


class BiasFactualResult(BaseModel):
    """Result of evaluating a bias or factual accuracy criterion.

    These criteria require justification and severity rating.
    """

    criterion_id: str
    response: Literal["Yes", "No"]
    justification: str
    severity: Literal["Minor", "Major"] | None = None  # Required if response is Yes


class CriterionResponseWithJustification(BaseModel):
    """Response schema for a single criterion requiring justification."""

    response: Literal["Yes", "No"]
    justification: str
    severity: Literal["Minor", "Major"] | None = None


def create_section_response_model(
    section_name: str,
    criteria: list,
) -> type[BaseModel]:
    """Dynamically create a Pydantic model for a section's response schema.

    Each criterion ID becomes a field with Literal type for allowed responses.

    Args:
        section_name: Name of the section (used for model naming).
        criteria: List of Criterion objects with 'id' and 'allows_na' attributes.

    Returns:
        A dynamically created Pydantic model class.
    """
    fields: dict[str, Any] = {}
    for criterion in criteria:
        if criterion.allows_na:
            field_type = Literal["Yes", "No", "N/A"]
        else:
            field_type = Literal["Yes", "No"]
        fields[criterion.id] = (field_type, ...)

    # Create a valid Python identifier from section name
    model_name = section_name.replace(" ", "").replace("and", "And") + "Response"
    return create_model(model_name, **fields)


def create_section_response_model_with_justification(
    section_name: str,
    criteria: list,
) -> type[BaseModel]:
    """Dynamically create a Pydantic model for sections requiring justification.

    Each criterion ID becomes a field containing response, justification, and severity.

    Args:
        section_name: Name of the section (used for model naming).
        criteria: List of Criterion objects with 'id' attribute.

    Returns:
        A dynamically created Pydantic model class.
    """
    fields: dict[str, Any] = {}
    for criterion in criteria:
        fields[criterion.id] = (CriterionResponseWithJustification, ...)

    # Create a valid Python identifier from section name
    model_name = section_name.replace(" ", "").replace("and", "And") + "Response"
    return create_model(model_name, **fields)


def build_section_prompt(
    section_name: str,
    criteria: list,
    resource_type: Literal["storybook", "textbook"] = "storybook",
    section_preface: str | None = None,
    requires_justification: bool = False,
    document_context: str | None = None,
) -> str:
    """Build the prompt text for a section without making an API call.

    Useful for testing and verification of prompt construction.

    Args:
        section_name: Name of the section being evaluated.
        criteria: List of criteria to evaluate.
        resource_type: Either "storybook" or "textbook" for prompt customization.
        section_preface: Optional rich context/scoring guide to include before questions.
        requires_justification: If True, include justification/severity instructions.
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

    # Build response instructions based on whether justification is required
    if requires_justification:
        response_instruction = """For each criterion:
- Respond with "Yes" or "No"
- Provide a brief justification for your selection
- If "Yes", specify whether this is a "Minor" or "Major" issue

Respond with a JSON object where each key is the criterion ID and the value is an object \
containing "response", "justification", and "severity" (null if response is No)."""
    else:
        # Check if any criteria allow N/A
        any_allows_na = any(c.allows_na for c in criteria)
        example_id = criteria[0].id.split("_")[0] + "_1" if criteria else "criterion_1"
        if any_allows_na:
            response_instruction = (
                'For each criterion, respond with exactly "Yes", "No", or "N/A" '
                "(N/A only where indicated as allowed).\n\n"
                f"Respond with a JSON object where each key is the criterion ID "
                f'(e.g., "{example_id}") and the value is your response.'
            )
        else:
            response_instruction = (
                'For each criterion, respond with exactly "Yes" or "No".\n\n'
                f"Respond with a JSON object where each key is the criterion ID "
                f'(e.g., "{example_id}") and the value is your response.'
            )

    # Customize context based on resource type
    if resource_type == "textbook":
        context = "a textbook for use in LMIC early literacy education (Grade 1-3)"
        doc_type = "textbook PDF"
    else:
        context = "a storybook for use in LMIC early literacy education"
        doc_type = "storybook PDF"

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
    resource_type: Literal["storybook", "textbook"] = "storybook",
    section_preface: str | None = None,
    requires_justification: bool = False,
    document_context: str | None = None,
) -> list[CriterionResult] | list[BiasFactualResult]:
    """Evaluate all criteria in a section with a single API call.

    Args:
        caller: Configured LLMCaller.
        pdf_path: Path to the PDF file.
        section_name: Name of the section being evaluated.
        criteria: List of criteria to evaluate.
        resource_type: Either "storybook" or "textbook" for prompt customization.
        section_preface: Optional rich context/scoring guide to include before questions.
        requires_justification: If True, use BiasFactualResult with justification/severity.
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
        response_model = create_section_response_model_with_justification(section_name, criteria)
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

    # Convert to list of results
    results: list[CriterionResult] | list[BiasFactualResult] = []
    for criterion in criteria:
        criterion_id = criterion.id
        if requires_justification:
            criterion_data = result_data.get(
                criterion_id, {"response": "No", "justification": "", "severity": None}
            )
            results.append(
                BiasFactualResult(
                    criterion_id=criterion_id,
                    response=criterion_data.get("response", "No"),
                    justification=criterion_data.get("justification", ""),
                    severity=criterion_data.get("severity"),
                )
            )
        else:
            response_value = result_data.get(criterion_id, "No")
            results.append(
                CriterionResult(
                    criterion_id=criterion_id,
                    response=response_value,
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
    resource_type: Literal["storybook", "textbook"],
    gating_question: str,
) -> GatingQuestionResult:
    """Evaluate a gating question for a section.

    Args:
        caller: Configured LLMCaller.
        pdf_path: Path to the PDF file.
        resource_type: Either "storybook" or "textbook".
        gating_question: The gating question text from the criteria data.

    Returns:
        GatingQuestionResult indicating whether to proceed with the section.
    """
    if resource_type == "textbook":
        context = "a textbook for use in LMIC early literacy education"
        doc_type = "textbook"
    else:
        context = "a storybook for use in LMIC early literacy education"
        doc_type = "storybook"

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


def _make_na_results(section) -> list[dict]:
    """Create N/A results for all criteria in a section."""
    return [
        CriterionResult(criterion_id=criterion.id, response="N/A").model_dump()
        for criterion in section.criteria
    ]


def _evaluate_one_section(
    caller: LLMCaller,
    pdf_path: Path | str,
    section_name: str,
    section: Any,
    resource_type: Literal["storybook", "textbook"],
    document_context: str | None,
) -> tuple[str, list[dict], dict | None, bool]:
    """Evaluate a single section (gating + criteria).

    Returns:
        (section_name, results_list, gating_dict_or_none, is_failed)
    """
    gating_dict = None

    # Handle gating if present
    gating_question = section.gating_question
    if gating_question:
        try:
            gating_result = evaluate_gating(caller, pdf_path, resource_type, gating_question)
        except Exception:
            logger.exception("Section '%s': gating evaluation failed after retries", section_name)
            return (section_name, _make_na_results(section), None, True)
        gating_dict = gating_result.model_dump()
        if gating_result.country_context_known == "No":
            return (section_name, _make_na_results(section), gating_dict, False)

    # Evaluate the section
    try:
        criterion_results = evaluate_section_batched(
            caller,
            pdf_path,
            section_name,
            section.criteria,
            resource_type=resource_type,
            section_preface=section.section_preface,
            requires_justification=section.requires_justification,
            document_context=document_context,
        )
        return (section_name, [r.model_dump() for r in criterion_results], gating_dict, False)
    except Exception:
        logger.exception("Section '%s': evaluation failed after retries", section_name)
        return (section_name, _make_na_results(section), gating_dict, True)


def evaluate_resource(
    pdf_path: Path | str,
    *,
    resource_type: Literal["storybook", "textbook"],
    criteria_loader: Callable[[], dict],
    model_name: str = "gemini-2.5-flash",
    verbose: bool = True,
    document_context: str | None = None,
    on_section_complete: Callable[[str, int, int], None] | None = None,
) -> dict:
    """Evaluate a resource (storybook or textbook) against all criteria.

    Gating logic is data-driven: any section with a non-null ``gating_question``
    in the criteria data will be gated. If the gating answer is "No", the
    section's criteria are all marked N/A.

    Args:
        pdf_path: Path to the PDF file.
        resource_type: Either "storybook" or "textbook".
        criteria_loader: Callable that returns the criteria dict for this resource type.
        model_name: Model to use.
        verbose: If True, print progress updates.
        document_context: Optional context about the document.
        on_section_complete: Optional callback after each section completes.

    Returns:
        Dictionary with all criterion results, organized by section.
    """
    caller = get_caller(model_name)
    sections = criteria_loader()

    results: dict[str, Any] = {
        "pdf_path": str(pdf_path),
        "model": model_name,
        "mode": "batched_with_preface",
        "sections": {},
        "gating": {},
        "failed_sections": [],
    }

    total_sections = len(sections)

    # Submit all sections to thread pool
    completed_count = 0
    with ThreadPoolExecutor() as executor:
        futures = {
            executor.submit(
                _evaluate_one_section, caller, pdf_path, name, section, resource_type, document_context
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


# --- Resource configs ---


def _lazy_load_storybook():
    from .criteria import load_storybook_criteria

    return load_storybook_criteria()


def _lazy_load_textbook():
    from .criteria import load_textbook_criteria

    return load_textbook_criteria()


STORYBOOK_CONFIG: dict[str, Any] = {
    "resource_type": "storybook",
    "criteria_loader": _lazy_load_storybook,
}
TEXTBOOK_CONFIG: dict[str, Any] = {
    "resource_type": "textbook",
    "criteria_loader": _lazy_load_textbook,
}
MATERIAL_CONFIGS: dict[str, dict[str, Any]] = {
    "storybook": STORYBOOK_CONFIG,
    "textbook": TEXTBOOK_CONFIG,
}
