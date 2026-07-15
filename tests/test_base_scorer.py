"""Tests for the base_scorer module."""

import json
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from pydantic import BaseModel

from evaluate_material_cli.base_scorer import (
    LESSON_PLAN_CONFIG,
    LESSON_PLAN_NUMERACY_CONFIG,
    MATERIAL_CONFIGS,
    STORYBOOK_CONFIG,
    STORYBOOK_DECODABLE_CONFIG,
    STORYBOOK_PICTURE_ADULT_CONFIG,
    STORYBOOK_PICTURE_CHILD_CONFIG,
    TEXTBOOK_CONFIG,
    BiasFactualResult,
    BinaryResponse,
    CriterionResponseWithJustification,
    CriterionResult,
    GatingQuestionResult,
    _lazy_load_lesson_plan,
    _lazy_load_lesson_plan_numeracy,
    _lazy_load_storybook,
    _lazy_load_storybook_decodable,
    _lazy_load_storybook_picture_adult,
    _lazy_load_storybook_picture_child,
    _lazy_load_textbook,
    build_section_prompt,
    create_section_response_model,
    create_section_response_model_with_justification,
    evaluate_gating,
    evaluate_resource,
    evaluate_section_batched,
)
from evaluate_material_cli.criteria import Criterion as CriterionModel
from evaluate_material_cli.criteria import CriterionType
from evaluate_material_cli.criteria import Section as SectionModel


def _c(id, question="Test?", allows_na=False):
    """Helper to create a Criterion model for tests."""
    return CriterionModel(
        id=id, question=question, criterion_type=CriterionType.POSITIVE, allows_na=allows_na
    )


def _s(
    name="Test",
    criteria=None,
    *,
    allows_na=False,
    gating_question=None,
    section_preface=None,
    requires_justification=False,
):
    """Helper to create a Section model for tests."""
    return SectionModel(
        name=name,
        criteria=criteria or [],
        allows_na=allows_na,
        gating_question=gating_question,
        section_preface=section_preface,
        requires_justification=requires_justification,
    )


class TestBinaryResponse:
    """Tests for BinaryResponse enum."""

    def test_yes_value(self):
        assert BinaryResponse.YES.value == "Yes"

    def test_no_value(self):
        assert BinaryResponse.NO.value == "No"

    def test_na_value(self):
        assert BinaryResponse.NA.value == "N/A"


class TestCriterionResult:
    """Tests for CriterionResult model."""

    def test_valid_yes_response(self):
        result = CriterionResult(criterion_id="test_1", response="Yes")
        assert result.criterion_id == "test_1"
        assert result.response == "Yes"

    def test_valid_no_response(self):
        result = CriterionResult(criterion_id="test_1", response="No")
        assert result.response == "No"

    def test_valid_na_response(self):
        result = CriterionResult(criterion_id="test_1", response="N/A")
        assert result.response == "N/A"

    def test_model_dump(self):
        result = CriterionResult(criterion_id="test_1", response="Yes")
        dumped = result.model_dump()
        assert dumped == {"criterion_id": "test_1", "response": "Yes"}


class TestBiasFactualResult:
    """Tests for BiasFactualResult model."""

    def test_valid_no_response(self):
        result = BiasFactualResult(
            criterion_id="bias_1",
            response="No",
            justification="No bias found",
        )
        assert result.response == "No"
        assert result.severity is None

    def test_valid_yes_response_with_severity(self):
        result = BiasFactualResult(
            criterion_id="bias_1",
            response="Yes",
            justification="Found stereotyping",
            severity="Major",
        )
        assert result.response == "Yes"
        assert result.severity == "Major"

    def test_model_dump(self):
        result = BiasFactualResult(
            criterion_id="factual_1",
            response="Yes",
            justification="Error found",
            severity="Minor",
        )
        dumped = result.model_dump()
        assert dumped == {
            "criterion_id": "factual_1",
            "response": "Yes",
            "justification": "Error found",
            "severity": "Minor",
        }


class TestCreateSectionResponseModel:
    """Tests for create_section_response_model function."""

    def test_creates_model_with_yes_no_fields(self):
        criteria = [_c("test_1"), _c("test_2")]
        model = create_section_response_model("Test Section", criteria)

        # Check that the model was created
        assert issubclass(model, BaseModel)
        assert "TestSectionResponse" in model.__name__

        # Check field types
        fields = model.model_fields
        assert "test_1" in fields
        assert "test_2" in fields

    def test_creates_model_with_na_for_allowed_criteria(self):
        criteria = [_c("test_1", allows_na=True), _c("test_2")]
        model = create_section_response_model("Test Section", criteria)

        # Validate by creating an instance
        instance = model(test_1="N/A", test_2="Yes")
        assert instance.test_1 == "N/A"
        assert instance.test_2 == "Yes"

    def test_model_rejects_invalid_response(self):
        criteria = [_c("test_1")]
        model = create_section_response_model("Test", criteria)

        with pytest.raises(Exception):  # Pydantic ValidationError
            model(test_1="Invalid")

    def test_model_name_handles_special_characters(self):
        criteria = [_c("test_1")]
        model = create_section_response_model("Bias and Factual", criteria)
        assert "BiasAndFactualResponse" in model.__name__


class TestCreateSectionResponseModelWithJustification:
    """Tests for create_section_response_model_with_justification function."""

    def test_creates_model_with_justification_fields(self):
        criteria = [_c("bias_1"), _c("factual_1")]
        model = create_section_response_model_with_justification("Bias", criteria)

        assert issubclass(model, BaseModel)
        fields = model.model_fields
        assert "bias_1" in fields
        assert "factual_1" in fields

    def test_model_accepts_valid_justification_response(self):
        criteria = [_c("bias_1")]
        model = create_section_response_model_with_justification("Bias", criteria)

        instance = model(
            bias_1=CriterionResponseWithJustification(
                response="Yes",
                justification="Found bias",
                severity="Major",
            )
        )
        assert instance.bias_1.response == "Yes"
        assert instance.bias_1.justification == "Found bias"
        assert instance.bias_1.severity == "Major"


class TestBuildSectionPrompt:
    """Tests for build_section_prompt function."""

    def test_includes_section_name(self):
        criteria = [_c("test_1", "Is this good?")]
        prompt = build_section_prompt("Test Section", criteria)
        assert 'section "Test Section"' in prompt

    def test_includes_criteria_questions(self):
        criteria = [_c("test_1", "First question?"), _c("test_2", "Second question?")]
        prompt = build_section_prompt("Test", criteria)
        assert "[test_1] First question?" in prompt
        assert "[test_2] Second question?" in prompt

    def test_includes_preface_when_provided(self):
        criteria = [_c("test_1")]
        prompt = build_section_prompt(
            "Test",
            criteria,
            section_preface="This is the scoring guide.",
        )
        assert "## Scoring Guide" in prompt
        assert "This is the scoring guide." in prompt

    def test_excludes_preface_when_not_provided(self):
        criteria = [_c("test_1")]
        prompt = build_section_prompt("Test", criteria, section_preface=None)
        assert "## Scoring Guide" not in prompt

    def test_includes_justification_instructions_when_required(self):
        criteria = [_c("bias_1", "Is biased?")]
        prompt = build_section_prompt(
            "Bias",
            criteria,
            requires_justification=True,
            resource_type="textbook",
        )
        assert "justification" in prompt
        assert '"Minor" or "Major"' in prompt
        assert 'If "Yes"' in prompt
        assert "null if response is No" in prompt

    def test_storybook_indicator_justification_instructions_treat_no_as_issue(self):
        criteria = [_c("bias_1", "Is the book free from bias?")]
        prompt = build_section_prompt(
            "Bias",
            criteria,
            requires_justification=True,
            resource_type="storybook",
        )
        assert "justification" in prompt
        assert 'If "No"' in prompt
        assert "null if response is Yes" in prompt

    @pytest.mark.parametrize("resource_type", ["lesson_plan", "lesson_plan_numeracy"])
    def test_lesson_plan_indicator_justification_instructions_treat_no_as_issue(self, resource_type):
        criteria = [_c("bias_1", "Is the resource free from bias?")]
        prompt = build_section_prompt(
            "Bias",
            criteria,
            requires_justification=True,
            resource_type=resource_type,
        )
        assert "justification" in prompt
        assert 'If "No"' in prompt
        assert "null if response is Yes" in prompt

    def test_includes_na_option_when_allowed(self):
        criteria = [_c("test_1", allows_na=True)]
        prompt = build_section_prompt("Test", criteria)
        assert '"N/A"' in prompt or "N/A" in prompt

    def test_storybook_resource_type(self):
        criteria = [_c("test_1")]
        prompt = build_section_prompt("Test", criteria, resource_type="storybook")
        assert "storybook" in prompt.lower()

    def test_textbook_resource_type(self):
        criteria = [_c("test_1")]
        prompt = build_section_prompt("Test", criteria, resource_type="textbook")
        assert "textbook" in prompt.lower()
        assert "Grade 1-3" in prompt

    def test_lesson_plan_resource_type(self):
        criteria = [_c("test_1")]
        prompt = build_section_prompt("Test", criteria, resource_type="lesson_plan")
        assert "lesson plan" in prompt.lower()


class TestEvaluateSectionBatched:
    """Tests for evaluate_section_batched function with mocked LLM caller."""

    @pytest.fixture
    def mock_caller(self):
        """Create a mock LLM caller."""
        caller = MagicMock()
        return caller

    @pytest.fixture
    def simple_criteria(self):
        """Simple criteria for testing."""
        return [_c("test_1", "Is this good?"), _c("test_2", "Is this better?")]

    @patch("evaluate_material_cli.base_scorer.LLMMessage")
    @patch("evaluate_material_cli.base_scorer.LLMDocument")
    def test_returns_criterion_results_for_simple_section(
        self, mock_llm_document, mock_llm_message, mock_caller, simple_criteria
    ):
        # Mock the API response
        mock_response = MagicMock()
        mock_response.Message = json.dumps({"test_1": "Yes", "test_2": "No"})
        mock_caller.call.return_value = mock_response

        results = evaluate_section_batched(
            mock_caller,
            Path("/fake/path.pdf"),
            "Test Section",
            simple_criteria,
        )

        assert len(results) == 2
        assert all(isinstance(r, CriterionResult) for r in results)
        assert results[0].criterion_id == "test_1"
        assert results[0].response == "Yes"
        assert results[1].criterion_id == "test_2"
        assert results[1].response == "No"

    @patch("evaluate_material_cli.base_scorer.LLMMessage")
    @patch("evaluate_material_cli.base_scorer.LLMDocument")
    def test_returns_bias_factual_results_when_justification_required(
        self, mock_llm_document, mock_llm_message, mock_caller
    ):
        criteria = [_c("bias_1", "Is biased?")]

        mock_response = MagicMock()
        mock_response.Message = json.dumps(
            {
                "bias_1": {
                    "response": "Yes",
                    "justification": "Contains stereotypes",
                    "severity": "Major",
                }
            }
        )
        mock_caller.call.return_value = mock_response

        results = evaluate_section_batched(
            mock_caller,
            Path("/fake/path.pdf"),
            "Bias",
            criteria,
            requires_justification=True,
        )

        assert len(results) == 1
        assert isinstance(results[0], BiasFactualResult)
        assert results[0].response == "Yes"
        assert results[0].justification == "Contains stereotypes"
        assert results[0].severity == "Major"

    @patch("evaluate_material_cli.base_scorer.LLMMessage")
    @patch("evaluate_material_cli.base_scorer.LLMDocument")
    def test_handles_missing_criterion_in_response(
        self, mock_llm_document, mock_llm_message, mock_caller, simple_criteria
    ):
        # Mock response missing one criterion
        mock_response = MagicMock()
        mock_response.Message = json.dumps({"test_1": "Yes"})  # test_2 is missing
        mock_caller.call.return_value = mock_response

        results = evaluate_section_batched(
            mock_caller,
            Path("/fake/path.pdf"),
            "Test Section",
            simple_criteria,
        )

        assert len(results) == 2
        assert results[0].response == "Yes"
        assert results[1].response == "No"  # Default for missing

    @patch("evaluate_material_cli.base_scorer.LLMDocument")
    @patch("evaluate_material_cli.base_scorer.LLMMessage")
    def test_passes_resource_type_to_prompt(
        self, mock_llm_message, mock_llm_document, mock_caller, simple_criteria
    ):
        mock_response = MagicMock()
        mock_response.Message = json.dumps({"test_1": "Yes", "test_2": "No"})
        mock_caller.call.return_value = mock_response

        evaluate_section_batched(
            mock_caller,
            Path("/fake/path.pdf"),
            "Test Section",
            simple_criteria,
            resource_type="textbook",
        )

        # Check the message content includes textbook
        call_args = mock_llm_message.call_args
        message_content = call_args[1]["Message"]
        assert "textbook" in message_content.lower()

    @patch("evaluate_material_cli.base_scorer.LLMDocument")
    @patch("evaluate_material_cli.base_scorer.LLMMessage")
    def test_includes_section_preface_in_message(
        self, mock_llm_message, mock_llm_document, mock_caller, simple_criteria
    ):
        mock_response = MagicMock()
        mock_response.Message = json.dumps({"test_1": "Yes", "test_2": "No"})
        mock_caller.call.return_value = mock_response

        evaluate_section_batched(
            mock_caller,
            Path("/fake/path.pdf"),
            "Test Section",
            simple_criteria,
            section_preface="Important context here.",
        )

        call_args = mock_llm_message.call_args
        message_content = call_args[1]["Message"]
        assert "Important context here." in message_content

    @patch("evaluate_material_cli.base_scorer.LLMMessage")
    @patch("evaluate_material_cli.base_scorer.LLMDocument")
    def test_creates_message_with_pdf_document(
        self, mock_llm_document, mock_llm_message, mock_caller, simple_criteria
    ):
        mock_response = MagicMock()
        mock_response.Message = json.dumps({"test_1": "Yes", "test_2": "No"})
        mock_caller.call.return_value = mock_response

        evaluate_section_batched(
            mock_caller,
            Path("/test/story.pdf"),
            "Test Section",
            simple_criteria,
        )

        # Check LLMDocument was called with the correct path
        mock_llm_document.assert_called_once_with(Path=Path("/test/story.pdf"))

    @patch("evaluate_material_cli.base_scorer.LLMMessage")
    @patch("evaluate_material_cli.base_scorer.LLMDocument")
    def test_uses_high_max_tokens(self, mock_llm_document, mock_llm_message, mock_caller, simple_criteria):
        mock_response = MagicMock()
        mock_response.Message = json.dumps({"test_1": "Yes", "test_2": "No"})
        mock_caller.call.return_value = mock_response

        evaluate_section_batched(
            mock_caller,
            Path("/fake/path.pdf"),
            "Test Section",
            simple_criteria,
        )

        call_kwargs = mock_caller.call.call_args[1]
        assert call_kwargs["max_tokens"] == 8192


class TestBuildSectionPromptDocumentContext:
    """Tests for build_section_prompt document_context parameter."""

    def test_includes_document_context_when_provided(self):
        criteria = [_c("test_1")]
        prompt = build_section_prompt(
            "Test",
            criteria,
            document_context="This is page 3 of 10.",
        )
        assert prompt.startswith("This is page 3 of 10.")

    def test_no_document_context_prefix_when_none(self):
        criteria = [_c("test_1")]
        prompt = build_section_prompt("Test", criteria, document_context=None)
        assert prompt.startswith("You are evaluating")


class TestGatingQuestionResult:
    """Tests for GatingQuestionResult model."""

    def test_yes_with_context(self):
        result = GatingQuestionResult(
            country_context_known="Yes",
            country_context="Kenya",
        )
        assert result.country_context_known == "Yes"
        assert result.country_context == "Kenya"

    def test_no_with_none_context(self):
        result = GatingQuestionResult(country_context_known="No")
        assert result.country_context_known == "No"
        assert result.country_context is None

    def test_model_dump(self):
        result = GatingQuestionResult(
            country_context_known="Yes",
            country_context="Uganda",
        )
        dumped = result.model_dump()
        assert dumped == {
            "country_context_known": "Yes",
            "country_context": "Uganda",
        }


class TestEvaluateGating:
    """Tests for evaluate_gating function."""

    @patch("evaluate_material_cli.base_scorer.LLMMessage")
    @patch("evaluate_material_cli.base_scorer.LLMDocument")
    def test_returns_gating_result_for_storybook(self, mock_doc, mock_msg):
        caller = MagicMock()
        mock_response = MagicMock()
        mock_response.Message = json.dumps({"country_context_known": "Yes", "country_context": "Kenya"})
        caller.call.return_value = mock_response

        result = evaluate_gating(caller, "/fake.pdf", "storybook", "Is the country context known?")

        assert isinstance(result, GatingQuestionResult)
        assert result.country_context_known == "Yes"
        assert result.country_context == "Kenya"
        # Check prompt contains storybook context
        prompt = mock_msg.call_args[1]["Message"]
        assert "storybook" in prompt

    @patch("evaluate_material_cli.base_scorer.LLMMessage")
    @patch("evaluate_material_cli.base_scorer.LLMDocument")
    def test_returns_gating_result_for_textbook(self, mock_doc, mock_msg):
        caller = MagicMock()
        mock_response = MagicMock()
        mock_response.Message = json.dumps({"country_context_known": "No", "country_context": None})
        caller.call.return_value = mock_response

        result = evaluate_gating(caller, "/fake.pdf", "textbook", "Is the country context known?")

        assert result.country_context_known == "No"
        prompt = mock_msg.call_args[1]["Message"]
        assert "textbook" in prompt

    @patch("evaluate_material_cli.base_scorer.LLMMessage")
    @patch("evaluate_material_cli.base_scorer.LLMDocument")
    def test_returns_gating_result_for_lesson_plan(self, mock_doc, mock_msg):
        caller = MagicMock()
        mock_response = MagicMock()
        mock_response.Message = json.dumps({"country_context_known": "Yes", "country_context": "Kenya"})
        caller.call.return_value = mock_response

        result = evaluate_gating(caller, "/fake.pdf", "lesson_plan", "Is the country context known?")

        assert result.country_context_known == "Yes"
        prompt = mock_msg.call_args[1]["Message"]
        assert "lesson plan" in prompt

    @patch("evaluate_material_cli.base_scorer.LLMMessage")
    @patch("evaluate_material_cli.base_scorer.LLMDocument")
    def test_includes_gating_question_in_prompt(self, mock_doc, mock_msg):
        caller = MagicMock()
        mock_response = MagicMock()
        mock_response.Message = json.dumps({"country_context_known": "No", "country_context": None})
        caller.call.return_value = mock_response

        evaluate_gating(caller, "/fake.pdf", "storybook", "Is the country context known from publisher?")

        prompt = mock_msg.call_args[1]["Message"]
        assert "Is the country context known from publisher?" in prompt


class TestEvaluateResource:
    """Tests for evaluate_resource function."""

    def _make_mock_caller(self, section_responses, gating_responses=None):
        """Helper to create a mock caller with predefined responses.

        Args:
            section_responses: dict mapping section names to response JSON dicts.
            gating_responses: list of gating response dicts (in call order).
        """
        caller = MagicMock()
        responses = []
        if gating_responses:
            for gr in gating_responses:
                resp = MagicMock()
                resp.Message = json.dumps(gr)
                responses.append(resp)
        for section_resp in section_responses.values():
            resp = MagicMock()
            resp.Message = json.dumps(section_resp)
            responses.append(resp)
        caller.call.side_effect = responses
        return caller

    def _simple_sections(self, *, with_gating=False):
        """Return a simple criteria dict for testing."""
        sections = {
            "Section A": _s(
                "Section A",
                [_c("a_1", "Q1?")],
            ),
            "Section B": _s(
                "Section B",
                [_c("b_1", "Q2?", allows_na=True)],
                allows_na=True if with_gating else False,
                gating_question="Is the country context known?" if with_gating else None,
            ),
        }
        return sections

    @patch("evaluate_material_cli.base_scorer.get_caller")
    @patch("evaluate_material_cli.base_scorer.evaluate_gating")
    @patch("evaluate_material_cli.base_scorer.evaluate_section_batched")
    def test_evaluates_all_sections_without_gating(
        self, mock_eval_section, mock_eval_gating, mock_get_caller
    ):
        sections = self._simple_sections(with_gating=False)
        mock_caller = MagicMock()
        mock_get_caller.return_value = mock_caller

        def section_response(caller, pdf, name, criteria, **kw):
            return {
                "Section A": [CriterionResult(criterion_id="a_1", response="Yes")],
                "Section B": [CriterionResult(criterion_id="b_1", response="No")],
            }[name]

        mock_eval_section.side_effect = section_response

        result = evaluate_resource(
            "/fake.pdf",
            resource_type="storybook",
            criteria_loader=lambda: sections,
            verbose=False,
        )

        assert result["sections"]["Section A"] == [{"criterion_id": "a_1", "response": "Yes"}]
        assert result["sections"]["Section B"] == [{"criterion_id": "b_1", "response": "No"}]
        assert result["gating"] == {}
        mock_eval_gating.assert_not_called()
        assert mock_eval_section.call_count == 2

    @patch("evaluate_material_cli.base_scorer.get_caller")
    @patch("evaluate_material_cli.base_scorer.evaluate_gating")
    @patch("evaluate_material_cli.base_scorer.evaluate_section_batched")
    def test_skips_gated_section_when_no(self, mock_eval_section, mock_eval_gating, mock_get_caller):
        sections = self._simple_sections(with_gating=True)
        mock_caller = MagicMock()
        mock_get_caller.return_value = mock_caller
        mock_eval_gating.return_value = GatingQuestionResult(country_context_known="No", country_context=None)
        mock_eval_section.return_value = [CriterionResult(criterion_id="a_1", response="Yes")]

        result = evaluate_resource(
            "/fake.pdf",
            resource_type="storybook",
            criteria_loader=lambda: sections,
            verbose=False,
        )

        # Section A evaluated normally
        assert result["sections"]["Section A"] == [{"criterion_id": "a_1", "response": "Yes"}]
        # Section B skipped - all N/A
        assert result["sections"]["Section B"] == [{"criterion_id": "b_1", "response": "N/A"}]
        # Gating result stored
        assert "Section B" in result["gating"]
        assert result["gating"]["Section B"]["country_context_known"] == "No"
        # Only Section A was evaluated via LLM
        assert mock_eval_section.call_count == 1

    @patch("evaluate_material_cli.base_scorer.get_caller")
    @patch("evaluate_material_cli.base_scorer.evaluate_gating")
    @patch("evaluate_material_cli.base_scorer.evaluate_section_batched")
    def test_evaluates_gated_section_when_yes(self, mock_eval_section, mock_eval_gating, mock_get_caller):
        sections = self._simple_sections(with_gating=True)
        mock_caller = MagicMock()
        mock_get_caller.return_value = mock_caller
        mock_eval_gating.return_value = GatingQuestionResult(
            country_context_known="Yes", country_context="Kenya"
        )

        def section_response(caller, pdf, name, criteria, **kw):
            return {
                "Section A": [CriterionResult(criterion_id="a_1", response="Yes")],
                "Section B": [CriterionResult(criterion_id="b_1", response="Yes")],
            }[name]

        mock_eval_section.side_effect = section_response

        result = evaluate_resource(
            "/fake.pdf",
            resource_type="storybook",
            criteria_loader=lambda: sections,
            verbose=False,
        )

        # Both sections evaluated normally
        assert result["sections"]["Section B"] == [{"criterion_id": "b_1", "response": "Yes"}]
        assert mock_eval_section.call_count == 2
        assert result["gating"]["Section B"]["country_context_known"] == "Yes"

    @patch("evaluate_material_cli.base_scorer.get_caller")
    @patch("evaluate_material_cli.base_scorer.evaluate_gating")
    @patch("evaluate_material_cli.base_scorer.evaluate_section_batched")
    def test_calls_on_section_complete_callback(self, mock_eval_section, mock_eval_gating, mock_get_caller):
        sections = self._simple_sections(with_gating=False)
        mock_get_caller.return_value = MagicMock()

        def section_response(caller, pdf, name, criteria, **kw):
            return {
                "Section A": [CriterionResult(criterion_id="a_1", response="Yes")],
                "Section B": [CriterionResult(criterion_id="b_1", response="No")],
            }[name]

        mock_eval_section.side_effect = section_response
        callback = MagicMock()

        evaluate_resource(
            "/fake.pdf",
            resource_type="storybook",
            criteria_loader=lambda: sections,
            verbose=False,
            on_section_complete=callback,
        )

        assert callback.call_count == 2
        called_sections = {c.args[0] for c in callback.call_args_list}
        assert called_sections == {"Section A", "Section B"}
        # All calls should have total=2 and completed values covering 1..2
        completed_values = sorted(c.args[1] for c in callback.call_args_list)
        assert completed_values == [1, 2]

    @patch("evaluate_material_cli.base_scorer.get_caller")
    @patch("evaluate_material_cli.base_scorer.evaluate_gating")
    @patch("evaluate_material_cli.base_scorer.evaluate_section_batched")
    def test_passes_document_context_to_section_eval(
        self, mock_eval_section, mock_eval_gating, mock_get_caller
    ):
        sections = self._simple_sections(with_gating=False)
        mock_get_caller.return_value = MagicMock()

        def section_response(caller, pdf, name, criteria, **kw):
            return {
                "Section A": [CriterionResult(criterion_id="a_1", response="Yes")],
                "Section B": [CriterionResult(criterion_id="b_1", response="No")],
            }[name]

        mock_eval_section.side_effect = section_response

        evaluate_resource(
            "/fake.pdf",
            resource_type="textbook",
            criteria_loader=lambda: sections,
            verbose=False,
            document_context="Page 1 of 5",
        )

        for c in mock_eval_section.call_args_list:
            assert c[1]["document_context"] == "Page 1 of 5"
            assert c[1]["resource_type"] == "textbook"

    @patch("evaluate_material_cli.base_scorer.get_caller")
    @patch("evaluate_material_cli.base_scorer.evaluate_gating")
    @patch("evaluate_material_cli.base_scorer.evaluate_section_batched")
    def test_missing_country_context_marks_new_lesson_plan_context_items_na(
        self, mock_eval_section, mock_eval_gating, mock_get_caller
    ):
        sections = {
            "Use of Visual Aids": _s(
                "Use of Visual Aids",
                [
                    _c("visual_aids_1"),
                    _c("visual_aids_3"),
                    _c("visual_aids_fail_2"),
                ],
            ),
            "Cultural Relevance and Representation": _s(
                "Cultural Relevance and Representation",
                [_c("cultural_1"), _c("cultural_fail_1")],
                allows_na=True,
            ),
        }
        mock_get_caller.return_value = MagicMock()

        def section_response(caller, pdf, name, criteria, **kw):
            assert name == "Use of Visual Aids"
            assert [c.id for c in criteria] == ["visual_aids_1"]
            return [CriterionResult(criterion_id="visual_aids_1", response="Yes")]

        mock_eval_section.side_effect = section_response

        result = evaluate_resource(
            "/fake.pdf",
            resource_type="lesson_plan_numeracy",
            criteria_loader=lambda: sections,
            verbose=False,
        )

        assert result["sections"]["Use of Visual Aids"] == [
            {"criterion_id": "visual_aids_1", "response": "Yes"},
            {"criterion_id": "visual_aids_3", "response": "N/A"},
            {"criterion_id": "visual_aids_fail_2", "response": "N/A"},
        ]
        assert result["sections"]["Cultural Relevance and Representation"] == [
            {"criterion_id": "cultural_1", "response": "N/A"},
            {"criterion_id": "cultural_fail_1", "response": "N/A"},
        ]
        mock_eval_gating.assert_not_called()
        assert mock_eval_section.call_count == 1

    @patch("evaluate_material_cli.base_scorer.get_caller")
    @patch("evaluate_material_cli.base_scorer.evaluate_gating")
    @patch("evaluate_material_cli.base_scorer.evaluate_section_batched")
    def test_passes_country_context_to_new_lesson_plan_prompts(
        self, mock_eval_section, mock_eval_gating, mock_get_caller
    ):
        sections = {"Section A": _s("Section A", [_c("a_1")])}
        mock_get_caller.return_value = MagicMock()
        mock_eval_section.return_value = [CriterionResult(criterion_id="a_1", response="Yes")]

        evaluate_resource(
            "/fake.pdf",
            resource_type="lesson_plan_literacy_phonics",
            criteria_loader=lambda: sections,
            verbose=False,
            document_context="Page 1 of 5",
            country_context="Kenya",
        )

        document_context = mock_eval_section.call_args.kwargs["document_context"]
        assert "Selected country context: Kenya" in document_context
        assert "Page 1 of 5" in document_context
        mock_eval_gating.assert_not_called()

    @patch("evaluate_material_cli.base_scorer.get_caller")
    @patch("evaluate_material_cli.base_scorer.evaluate_gating")
    @patch("evaluate_material_cli.base_scorer.evaluate_section_batched")
    def test_missing_country_context_marks_storybook_picture_cultural_relevancy_na(
        self, mock_eval_section, mock_eval_gating, mock_get_caller
    ):
        sections = {
            "Topical Interest and Story Structure": _s(
                "Topical Interest and Story Structure",
                [_c("topical_1")],
            ),
            "Cultural Relevancy": _s(
                "Cultural Relevancy",
                [_c("cultural_1"), _c("cultural_fail_1")],
                allows_na=True,
            ),
        }
        mock_get_caller.return_value = MagicMock()
        mock_eval_section.return_value = [CriterionResult(criterion_id="topical_1", response="Yes")]

        result = evaluate_resource(
            "/fake.pdf",
            resource_type="storybook_picture_child",
            criteria_loader=lambda: sections,
            verbose=False,
        )

        assert result["sections"]["Topical Interest and Story Structure"] == [
            {"criterion_id": "topical_1", "response": "Yes"}
        ]
        assert result["sections"]["Cultural Relevancy"] == [
            {"criterion_id": "cultural_1", "response": "N/A"},
            {"criterion_id": "cultural_fail_1", "response": "N/A"},
        ]
        mock_eval_gating.assert_not_called()
        assert mock_eval_section.call_count == 1

    @patch("evaluate_material_cli.base_scorer.get_caller")
    @patch("evaluate_material_cli.base_scorer.evaluate_gating")
    @patch("evaluate_material_cli.base_scorer.evaluate_section_batched")
    def test_passes_country_context_to_storybook_picture_prompts(
        self, mock_eval_section, mock_eval_gating, mock_get_caller
    ):
        sections = {"Section A": _s("Section A", [_c("a_1")])}
        mock_get_caller.return_value = MagicMock()
        mock_eval_section.return_value = [CriterionResult(criterion_id="a_1", response="Yes")]

        evaluate_resource(
            "/fake.pdf",
            resource_type="storybook_picture_adult",
            criteria_loader=lambda: sections,
            verbose=False,
            document_context="Page 1 of 5",
            country_context="Kenya",
        )

        document_context = mock_eval_section.call_args.kwargs["document_context"]
        assert "Selected country context: Kenya" in document_context
        assert "Page 1 of 5" in document_context
        mock_eval_gating.assert_not_called()

    @patch("evaluate_material_cli.base_scorer.get_caller")
    @patch("evaluate_material_cli.base_scorer.evaluate_gating")
    @patch("evaluate_material_cli.base_scorer.evaluate_section_batched")
    def test_missing_country_context_marks_textbook_topical_relevancy_na(
        self, mock_eval_section, mock_eval_gating, mock_get_caller
    ):
        sections = {
            "Level and Complexity of Text": _s(
                "Level and Complexity of Text",
                [_c("level_1")],
            ),
            "Topical Relevancy": _s(
                "Topical Relevancy",
                [_c("topical_1"), _c("topical_fail_1")],
                allows_na=True,
            ),
        }
        mock_get_caller.return_value = MagicMock()
        mock_eval_section.return_value = [CriterionResult(criterion_id="level_1", response="Yes")]

        result = evaluate_resource(
            "/fake.pdf",
            resource_type="textbook_numeracy_independent_use",
            criteria_loader=lambda: sections,
            verbose=False,
        )

        assert result["sections"]["Level and Complexity of Text"] == [
            {"criterion_id": "level_1", "response": "Yes"}
        ]
        assert result["sections"]["Topical Relevancy"] == [
            {"criterion_id": "topical_1", "response": "N/A"},
            {"criterion_id": "topical_fail_1", "response": "N/A"},
        ]
        mock_eval_gating.assert_not_called()
        assert mock_eval_section.call_count == 1

    @patch("evaluate_material_cli.base_scorer.get_caller")
    @patch("evaluate_material_cli.base_scorer.evaluate_gating")
    @patch("evaluate_material_cli.base_scorer.evaluate_section_batched")
    def test_passes_country_context_to_textbook_variant_prompts(
        self, mock_eval_section, mock_eval_gating, mock_get_caller
    ):
        sections = {"Section A": _s("Section A", [_c("a_1")])}
        mock_get_caller.return_value = MagicMock()
        mock_eval_section.return_value = [CriterionResult(criterion_id="a_1", response="Yes")]

        evaluate_resource(
            "/fake.pdf",
            resource_type="textbook_literacy_teacher_mediated",
            criteria_loader=lambda: sections,
            verbose=False,
            document_context="Page 1 of 5",
            country_context="Kenya",
        )

        document_context = mock_eval_section.call_args.kwargs["document_context"]
        assert "Selected country context: Kenya" in document_context
        assert "Page 1 of 5" in document_context
        mock_eval_gating.assert_not_called()

    @patch("evaluate_material_cli.base_scorer.get_caller")
    @patch("evaluate_material_cli.base_scorer.evaluate_gating")
    @patch("evaluate_material_cli.base_scorer.evaluate_section_batched")
    def test_verbose_prints_progress(self, mock_eval_section, mock_eval_gating, mock_get_caller, capsys):
        sections = self._simple_sections(with_gating=True)
        mock_get_caller.return_value = MagicMock()
        mock_eval_gating.return_value = GatingQuestionResult(country_context_known="No", country_context=None)
        mock_eval_section.return_value = [CriterionResult(criterion_id="a_1", response="Yes")]

        evaluate_resource(
            "/fake.pdf",
            resource_type="storybook",
            criteria_loader=lambda: sections,
            verbose=True,
        )

        captured = capsys.readouterr()
        assert "Section B: skipped (N/A)" in captured.out
        assert "Section A" in captured.out

    @patch("evaluate_material_cli.base_scorer.get_caller")
    @patch("evaluate_material_cli.base_scorer.evaluate_gating")
    @patch("evaluate_material_cli.base_scorer.evaluate_section_batched")
    def test_verbose_prints_yes_count(self, mock_eval_section, mock_eval_gating, mock_get_caller, capsys):
        sections = self._simple_sections(with_gating=True)
        mock_get_caller.return_value = MagicMock()
        mock_eval_gating.return_value = GatingQuestionResult(
            country_context_known="Yes", country_context="Uganda"
        )

        def section_response(caller, pdf, name, criteria, **kw):
            return {
                "Section A": [CriterionResult(criterion_id="a_1", response="Yes")],
                "Section B": [CriterionResult(criterion_id="b_1", response="No")],
            }[name]

        mock_eval_section.side_effect = section_response

        evaluate_resource(
            "/fake.pdf",
            resource_type="storybook",
            criteria_loader=lambda: sections,
            verbose=True,
        )

        captured = capsys.readouterr()
        # Check that section names and yes counts appear (order-independent)
        assert "Section A" in captured.out
        assert "Section B" in captured.out
        assert "1/1 Yes" in captured.out

    @patch("evaluate_material_cli.base_scorer.get_caller")
    @patch("evaluate_material_cli.base_scorer.evaluate_section_batched")
    def test_result_structure(self, mock_eval_section, mock_get_caller):
        sections = self._simple_sections(with_gating=False)
        mock_get_caller.return_value = MagicMock()

        def section_response(caller, pdf, name, criteria, **kw):
            return {
                "Section A": [CriterionResult(criterion_id="a_1", response="Yes")],
                "Section B": [CriterionResult(criterion_id="b_1", response="No")],
            }[name]

        mock_eval_section.side_effect = section_response

        result = evaluate_resource(
            "/fake.pdf",
            resource_type="storybook",
            criteria_loader=lambda: sections,
            model_name="test-model",
            verbose=False,
        )

        assert result["pdf_path"] == "/fake.pdf"
        assert result["model"] == "test-model"
        assert result["mode"] == "batched_with_preface"
        assert "sections" in result
        assert "gating" in result
        assert "failed_sections" in result


class TestEvaluateResourceParallel:
    """Tests verifying parallel execution behaviour (order-independent assertions)."""

    @patch("evaluate_material_cli.base_scorer.get_caller")
    @patch("evaluate_material_cli.base_scorer.evaluate_gating")
    @patch("evaluate_material_cli.base_scorer.evaluate_section_batched")
    def test_parallel_execution_all_sections_present(
        self, mock_eval_section, mock_eval_gating, mock_get_caller
    ):
        """All sections appear in results regardless of execution order."""
        sections = {
            "Section A": _s("Section A", [_c("a_1")]),
            "Section B": _s("Section B", [_c("b_1")]),
            "Section C": _s("Section C", [_c("c_1")]),
        }
        mock_get_caller.return_value = MagicMock()

        def section_response(caller, pdf, name, criteria, **kw):
            return {
                "Section A": [CriterionResult(criterion_id="a_1", response="Yes")],
                "Section B": [CriterionResult(criterion_id="b_1", response="No")],
                "Section C": [CriterionResult(criterion_id="c_1", response="Yes")],
            }[name]

        mock_eval_section.side_effect = section_response

        result = evaluate_resource(
            "/fake.pdf",
            resource_type="storybook",
            criteria_loader=lambda: sections,
            verbose=False,
        )

        assert set(result["sections"].keys()) == {"Section A", "Section B", "Section C"}
        assert result["sections"]["Section A"] == [{"criterion_id": "a_1", "response": "Yes"}]
        assert result["sections"]["Section B"] == [{"criterion_id": "b_1", "response": "No"}]
        assert result["sections"]["Section C"] == [{"criterion_id": "c_1", "response": "Yes"}]

    @patch("evaluate_material_cli.base_scorer.get_caller")
    @patch("evaluate_material_cli.base_scorer.evaluate_gating")
    @patch("evaluate_material_cli.base_scorer.evaluate_section_batched")
    def test_parallel_callback_completed_counts_are_correct(
        self, mock_eval_section, mock_eval_gating, mock_get_caller
    ):
        """Callback gets incrementing completed counts 1..N, all totals = N."""
        sections = {
            "Section A": _s("Section A", [_c("a_1")]),
            "Section B": _s("Section B", [_c("b_1")]),
            "Section C": _s("Section C", [_c("c_1")]),
        }
        mock_get_caller.return_value = MagicMock()

        def section_response(caller, pdf, name, criteria, **kw):
            return [CriterionResult(criterion_id=criteria[0].id, response="Yes")]

        mock_eval_section.side_effect = section_response
        callback = MagicMock()

        evaluate_resource(
            "/fake.pdf",
            resource_type="storybook",
            criteria_loader=lambda: sections,
            verbose=False,
            on_section_complete=callback,
        )

        assert callback.call_count == 3
        completed_values = sorted(c.args[1] for c in callback.call_args_list)
        assert completed_values == [1, 2, 3]
        assert all(c.args[2] == 3 for c in callback.call_args_list)

    @patch("evaluate_material_cli.base_scorer.get_caller")
    @patch("evaluate_material_cli.base_scorer.evaluate_gating")
    @patch("evaluate_material_cli.base_scorer.evaluate_section_batched")
    def test_parallel_mixed_success_and_failure(self, mock_eval_section, mock_eval_gating, mock_get_caller):
        """Some sections succeed, one fails — all present in results, failed tracked."""
        sections = {
            "Section A": _s("Section A", [_c("a_1")]),
            "Section B": _s("Section B", [_c("b_1")]),
            "Section C": _s("Section C", [_c("c_1")]),
        }
        mock_get_caller.return_value = MagicMock()

        def section_response(caller, pdf, name, criteria, **kw):
            if name == "Section B":
                raise RuntimeError("boom")
            return [CriterionResult(criterion_id=criteria[0].id, response="Yes")]

        mock_eval_section.side_effect = section_response

        result = evaluate_resource(
            "/fake.pdf",
            resource_type="storybook",
            criteria_loader=lambda: sections,
            verbose=False,
        )

        assert set(result["sections"].keys()) == {"Section A", "Section B", "Section C"}
        assert result["sections"]["Section A"] == [{"criterion_id": "a_1", "response": "Yes"}]
        assert result["sections"]["Section B"] == [{"criterion_id": "b_1", "response": "N/A"}]
        assert result["sections"]["Section C"] == [{"criterion_id": "c_1", "response": "Yes"}]
        assert result["failed_sections"] == ["Section B"]

    @patch("evaluate_material_cli.base_scorer.get_caller")
    @patch("evaluate_material_cli.base_scorer.evaluate_gating")
    @patch("evaluate_material_cli.base_scorer.evaluate_section_batched")
    def test_parallel_gated_sections_handled(self, mock_eval_section, mock_eval_gating, mock_get_caller):
        """Gated sections are handled correctly with parallel execution."""
        sections = {
            "Section A": _s("Section A", [_c("a_1")]),
            "Section B": _s(
                "Section B",
                [_c("b_1")],
                gating_question="Is the country context known?",
            ),
        }
        mock_get_caller.return_value = MagicMock()
        mock_eval_gating.return_value = GatingQuestionResult(country_context_known="No", country_context=None)

        def section_response(caller, pdf, name, criteria, **kw):
            return [CriterionResult(criterion_id=criteria[0].id, response="Yes")]

        mock_eval_section.side_effect = section_response

        result = evaluate_resource(
            "/fake.pdf",
            resource_type="storybook",
            criteria_loader=lambda: sections,
            verbose=False,
        )

        assert result["sections"]["Section A"] == [{"criterion_id": "a_1", "response": "Yes"}]
        assert result["sections"]["Section B"] == [{"criterion_id": "b_1", "response": "N/A"}]
        assert "Section B" in result["gating"]


class TestEvaluateResourceErrorHandling:
    """Tests for error handling in evaluate_resource."""

    def _simple_sections(self):
        return {
            "Section A": _s("Section A", [_c("a_1", "Q1?")]),
            "Section B": _s("Section B", [_c("b_1", "Q2?")]),
        }

    @patch("evaluate_material_cli.base_scorer.get_caller")
    @patch("evaluate_material_cli.base_scorer.evaluate_gating")
    @patch("evaluate_material_cli.base_scorer.evaluate_section_batched")
    def test_section_failure_marks_failed_na(self, mock_eval_section, mock_eval_gating, mock_get_caller):
        """When one section raises, its results should be N/A and it should be tracked in failed_sections."""
        sections = self._simple_sections()
        mock_get_caller.return_value = MagicMock()

        def section_response(caller, pdf, name, criteria, **kw):
            if name == "Section A":
                return [CriterionResult(criterion_id="a_1", response="Yes")]
            raise RuntimeError("LLM exploded")

        mock_eval_section.side_effect = section_response

        result = evaluate_resource(
            "/fake.pdf",
            resource_type="storybook",
            criteria_loader=lambda: sections,
            verbose=False,
        )

        assert result["sections"]["Section A"] == [{"criterion_id": "a_1", "response": "Yes"}]
        assert result["sections"]["Section B"] == [{"criterion_id": "b_1", "response": "N/A"}]
        assert "Section B" in result["failed_sections"]

    @patch("evaluate_material_cli.base_scorer.get_caller")
    @patch("evaluate_material_cli.base_scorer.evaluate_gating")
    @patch("evaluate_material_cli.base_scorer.evaluate_section_batched")
    def test_section_failure_still_calls_callback(self, mock_eval_section, mock_eval_gating, mock_get_caller):
        """Callback should fire even for failed sections."""
        sections = self._simple_sections()
        mock_get_caller.return_value = MagicMock()

        def section_response(caller, pdf, name, criteria, **kw):
            if name == "Section A":
                return [CriterionResult(criterion_id="a_1", response="Yes")]
            raise RuntimeError("LLM exploded")

        mock_eval_section.side_effect = section_response
        callback = MagicMock()

        evaluate_resource(
            "/fake.pdf",
            resource_type="storybook",
            criteria_loader=lambda: sections,
            verbose=False,
            on_section_complete=callback,
        )

        assert callback.call_count == 2
        called_sections = {c.args[0] for c in callback.call_args_list}
        assert called_sections == {"Section A", "Section B"}

    @patch("evaluate_material_cli.base_scorer.get_caller")
    @patch("evaluate_material_cli.base_scorer.evaluate_gating")
    @patch("evaluate_material_cli.base_scorer.evaluate_section_batched")
    def test_all_sections_fail_returns_result(self, mock_eval_section, mock_eval_gating, mock_get_caller):
        """When all sections fail, result dict is still returned with all N/A."""
        sections = self._simple_sections()
        mock_get_caller.return_value = MagicMock()
        mock_eval_section.side_effect = RuntimeError("boom")

        result = evaluate_resource(
            "/fake.pdf",
            resource_type="storybook",
            criteria_loader=lambda: sections,
            verbose=False,
        )

        assert result["sections"]["Section A"] == [{"criterion_id": "a_1", "response": "N/A"}]
        assert result["sections"]["Section B"] == [{"criterion_id": "b_1", "response": "N/A"}]
        assert set(result["failed_sections"]) == {"Section A", "Section B"}

    @patch("evaluate_material_cli.base_scorer.get_caller")
    @patch("evaluate_material_cli.base_scorer.evaluate_gating")
    @patch("evaluate_material_cli.base_scorer.evaluate_section_batched")
    def test_gating_failure_marks_section_failed(self, mock_eval_section, mock_eval_gating, mock_get_caller):
        """When evaluate_gating raises for a gated section, it should be marked failed with N/A results."""
        sections = {
            "Section A": _s("Section A", [_c("a_1", "Q1?")]),
            "Section B": _s(
                "Section B",
                [_c("b_1", "Q2?")],
                gating_question="Is the country context known?",
            ),
        }
        mock_get_caller.return_value = MagicMock()
        mock_eval_gating.side_effect = RuntimeError("gating exploded")
        mock_eval_section.return_value = [CriterionResult(criterion_id="a_1", response="Yes")]

        result = evaluate_resource(
            "/fake.pdf",
            resource_type="storybook",
            criteria_loader=lambda: sections,
            verbose=False,
        )

        assert result["sections"]["Section A"] == [{"criterion_id": "a_1", "response": "Yes"}]
        assert result["sections"]["Section B"] == [{"criterion_id": "b_1", "response": "N/A"}]
        assert "Section B" in result["failed_sections"]


class TestMaterialConfigs:
    """Tests for MATERIAL_CONFIGS and lazy loaders."""

    def test_storybook_config_has_required_keys(self):
        assert STORYBOOK_CONFIG["resource_type"] == "storybook"
        assert callable(STORYBOOK_CONFIG["criteria_loader"])

    def test_storybook_variant_configs_have_required_keys(self):
        assert STORYBOOK_DECODABLE_CONFIG["resource_type"] == "storybook_decodable"
        assert callable(STORYBOOK_DECODABLE_CONFIG["criteria_loader"])
        assert STORYBOOK_PICTURE_CHILD_CONFIG["resource_type"] == "storybook_picture_child"
        assert callable(STORYBOOK_PICTURE_CHILD_CONFIG["criteria_loader"])
        assert STORYBOOK_PICTURE_ADULT_CONFIG["resource_type"] == "storybook_picture_adult"
        assert callable(STORYBOOK_PICTURE_ADULT_CONFIG["criteria_loader"])

    def test_textbook_config_has_required_keys(self):
        assert TEXTBOOK_CONFIG["resource_type"] == "textbook"
        assert callable(TEXTBOOK_CONFIG["criteria_loader"])

    def test_lesson_plan_config_has_required_keys(self):
        assert LESSON_PLAN_CONFIG["resource_type"] == "lesson_plan"
        assert callable(LESSON_PLAN_CONFIG["criteria_loader"])

    def test_lesson_plan_numeracy_config_has_required_keys(self):
        assert LESSON_PLAN_NUMERACY_CONFIG["resource_type"] == "lesson_plan_numeracy"
        assert callable(LESSON_PLAN_NUMERACY_CONFIG["criteria_loader"])

    def test_material_configs_has_all_types(self):
        assert "storybook" in MATERIAL_CONFIGS
        assert "storybook_decodable" in MATERIAL_CONFIGS
        assert "storybook_picture_child" in MATERIAL_CONFIGS
        assert "storybook_picture_adult" in MATERIAL_CONFIGS
        assert "textbook" in MATERIAL_CONFIGS
        assert "lesson_plan" in MATERIAL_CONFIGS
        assert "lesson_plan_numeracy" in MATERIAL_CONFIGS
        assert "lesson_plan_literacy_phonics" in MATERIAL_CONFIGS
        assert "lesson_plan_literacy_vocabulary" in MATERIAL_CONFIGS
        assert "lesson_plan_literacy_grammar" in MATERIAL_CONFIGS
        assert "lesson_plan_literacy_writing" in MATERIAL_CONFIGS
        assert "lesson_plan_literacy_reading_comprehension" in MATERIAL_CONFIGS
        assert "lesson_plan_literacy_handwriting" in MATERIAL_CONFIGS
        assert MATERIAL_CONFIGS["storybook"] is STORYBOOK_CONFIG
        assert MATERIAL_CONFIGS["storybook_decodable"] is STORYBOOK_DECODABLE_CONFIG
        assert MATERIAL_CONFIGS["storybook_picture_child"] is STORYBOOK_PICTURE_CHILD_CONFIG
        assert MATERIAL_CONFIGS["storybook_picture_adult"] is STORYBOOK_PICTURE_ADULT_CONFIG
        assert MATERIAL_CONFIGS["textbook"] is TEXTBOOK_CONFIG
        assert MATERIAL_CONFIGS["lesson_plan"] is LESSON_PLAN_CONFIG
        assert MATERIAL_CONFIGS["lesson_plan_numeracy"] is LESSON_PLAN_NUMERACY_CONFIG

    def test_lazy_load_storybook_returns_criteria(self):
        result = _lazy_load_storybook()
        assert isinstance(result, dict)
        assert "Cultural Relevancy" in result

    def test_lazy_load_storybook_variants_return_criteria(self):
        decodable = _lazy_load_storybook_decodable()
        picture_child = _lazy_load_storybook_picture_child()
        picture_adult = _lazy_load_storybook_picture_adult()

        assert "Topical Interest and Story Structure" in decodable
        assert "Cultural Relevancy" not in decodable
        assert "Bias" in decodable
        assert "Cultural Relevancy" in picture_child
        assert "Cultural Relevancy" in picture_adult
        assert "Factual Accuracy" in picture_child
        assert "Factual Accuracy" in picture_adult

    def test_lazy_load_textbook_returns_criteria(self):
        result = _lazy_load_textbook()
        assert isinstance(result, dict)
        assert "Topical Relevancy" in result

    def test_lazy_load_lesson_plan_returns_criteria(self):
        result = _lazy_load_lesson_plan()
        assert isinstance(result, dict)
        assert "Clarity of Learning Objectives" in result

    def test_lazy_load_lesson_plan_numeracy_returns_criteria(self):
        result = _lazy_load_lesson_plan_numeracy()
        assert isinstance(result, dict)
        assert "Clarity of Learning Objectives" in result
        assert "Numeracy Subject-Specific Checks" in result
