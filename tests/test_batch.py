"""Tests for provider batch-API execution."""

from __future__ import annotations

import json
import threading
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from evaluate_material_cli import base_scorer, batch, runner


class _FakeCaller:
    """Minimal stand-in for an fdllm LLMCaller."""

    Token_Window = 1000

    def _proc_call_args(self, messages, max_tokens, response_schema, **kwargs):
        return {"model": "m", "prompt": messages, "max_tokens": max_tokens, **kwargs}

    def format_output(self, raw, response_schema=None):
        return SimpleNamespace(Message=f"formatted:{raw}")


class _RecordingBackend:
    name = "fake"

    def __init__(self, fail_ids=(), raise_exc=None, drop_ids=()):
        self.batches: list[list[str]] = []
        self.fail_ids = set(fail_ids)
        self.raise_exc = raise_exc
        self.drop_ids = set(drop_ids)

    def run(self, requests):
        self.batches.append([r.params["prompt"] for r in requests])
        if self.raise_exc:
            raise self.raise_exc
        out = {}
        for r in requests:
            if r.params["prompt"] in self.drop_ids:
                continue
            if r.params["prompt"] in self.fail_ids:
                out[r.custom_id] = batch.BatchItemError("errored")
            else:
                out[r.custom_id] = r.params["prompt"].upper()
        return out


def _call_concurrently(caller, prompts):
    results: dict[str, object] = {}

    def worker(prompt):
        try:
            results[prompt] = caller.call(prompt, max_tokens=10).Message
        except Exception as exc:
            results[prompt] = exc

    threads = [threading.Thread(target=worker, args=(p,)) for p in prompts]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=10)
    return results


def test_concurrent_calls_share_one_batch() -> None:
    backend = _RecordingBackend()
    caller = batch.BatchingCaller(_FakeCaller(), backend=backend, flush_after=0.2)

    results = _call_concurrently(caller, ["a", "b", "c"])

    assert results == {"a": "formatted:A", "b": "formatted:B", "c": "formatted:C"}
    assert len(backend.batches) == 1
    assert sorted(backend.batches[0]) == ["a", "b", "c"]
    assert caller.Token_Window == 1000  # attributes pass through to the wrapped caller


def test_item_errors_missing_results_and_batch_failures_raise() -> None:
    backend = _RecordingBackend(fail_ids={"bad"}, drop_ids={"lost"})
    caller = batch.BatchingCaller(_FakeCaller(), backend=backend, flush_after=0.1)
    results = _call_concurrently(caller, ["ok", "bad", "lost"])
    assert results["ok"] == "formatted:OK"
    assert isinstance(results["bad"], batch.BatchItemError)
    assert isinstance(results["lost"], batch.BatchItemError)

    failing = batch.BatchingCaller(
        _FakeCaller(), backend=_RecordingBackend(raise_exc=RuntimeError("down")), flush_after=0.05
    )
    with pytest.raises(RuntimeError, match="down"):
        failing.call("x", max_tokens=10)


def test_size_limits_split_batches() -> None:
    backend = _RecordingBackend()
    caller = batch.BatchingCaller(_FakeCaller(), backend=backend, flush_after=0.3, max_requests=2)
    _call_concurrently(caller, ["a", "b", "c", "d", "e"])
    assert sum(len(b) for b in backend.batches) == 5
    assert all(len(b) <= 2 for b in backend.batches)

    backend = _RecordingBackend()
    caller = batch.BatchingCaller(_FakeCaller(), backend=backend, flush_after=0.3, max_bytes=1)
    _call_concurrently(caller, ["a", "b"])
    assert sorted(len(b) for b in backend.batches) == [1, 1]


def test_unsupported_caller_is_rejected() -> None:
    assert not batch.supports_batch(_FakeCaller())
    with pytest.raises(ValueError, match="not supported"):
        batch.BatchingCaller(_FakeCaller())


def test_get_batching_caller_is_shared_per_model(monkeypatch: pytest.MonkeyPatch) -> None:
    import fdllm.helpers

    monkeypatch.setattr(batch, "_SHARED_CALLERS", {})
    monkeypatch.setattr(batch, "_BACKENDS", {"_FakeCaller": lambda caller, poll: _RecordingBackend()})
    monkeypatch.setattr(fdllm.helpers, "get_caller", lambda name: _FakeCaller())

    first = batch.get_batching_caller("m1")
    assert batch.get_batching_caller("m1") is first
    assert batch.get_batching_caller("m2") is not first


def _pending(custom_id: str, params: dict) -> batch._Pending:
    return batch._Pending(custom_id=custom_id, params=params, size=1)


def test_anthropic_backend(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(batch.time, "sleep", lambda _s: None)
    batches = Mock()
    batches.create.return_value = SimpleNamespace(id="b1", processing_status="in_progress")
    batches.retrieve.return_value = SimpleNamespace(id="b1", processing_status="ended")
    batches.results.return_value = [
        SimpleNamespace(custom_id="1", result=SimpleNamespace(type="succeeded", message="msg")),
        SimpleNamespace(custom_id="2", result=SimpleNamespace(type="errored", error="boom")),
    ]
    client = SimpleNamespace(beta=SimpleNamespace(messages=SimpleNamespace(batches=batches)))
    backend = batch._AnthropicBackend(SimpleNamespace(Client=client), poll_interval=0)

    out = backend.run([_pending("1", {"model": "c"}), _pending("2", {"model": "c"})])

    assert batches.create.call_args.kwargs["requests"][0] == {"custom_id": "1", "params": {"model": "c"}}
    assert out["1"] == "msg"
    assert isinstance(out["2"], batch.BatchItemError)


def _chat_completion_body() -> dict:
    return {
        "id": "c1",
        "object": "chat.completion",
        "created": 0,
        "model": "gpt",
        "choices": [
            {
                "index": 0,
                "finish_reason": "stop",
                "message": {"role": "assistant", "content": "{}"},
            }
        ],
    }


def test_openai_backend(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(batch.time, "sleep", lambda _s: None)
    uploaded: dict = {}

    def create_file(file, purpose):
        uploaded["lines"] = [json.loads(line) for line in file[1].decode().splitlines()]
        return SimpleNamespace(id="f-in")

    output = json.dumps({"custom_id": "1", "response": {"status_code": 200, "body": _chat_completion_body()}})
    errors = json.dumps({"custom_id": "2", "response": {"status_code": 400, "body": {}}, "error": "bad"})
    files = SimpleNamespace(
        create=create_file,
        content=lambda fid: SimpleNamespace(text={"f-out": output + "\n\n", "f-err": errors}[fid]),
    )
    done = SimpleNamespace(
        id="b1", status="completed", output_file_id="f-out", error_file_id="f-err", errors=None
    )
    batches = SimpleNamespace(
        create=Mock(return_value=SimpleNamespace(id="b1", status="validating")),
        retrieve=Mock(return_value=done),
    )
    client = SimpleNamespace(files=files, batches=batches)
    caller = SimpleNamespace(Func=SimpleNamespace(__self__=SimpleNamespace(_client=client)))
    backend = batch._OpenAIBackend(caller, poll_interval=0)

    out = backend.run(
        [
            _pending("1", {"model": "gpt", "extra_body": {"x": 1}}),
            _pending("2", {"model": "gpt", "extra_body": {}}),
        ]
    )

    assert uploaded["lines"][0]["body"] == {"model": "gpt", "x": 1}
    assert uploaded["lines"][0]["url"] == "/v1/chat/completions"
    assert out["1"].choices[0].message.content == "{}"
    assert isinstance(out["2"], batch.BatchItemError)

    batches.retrieve.return_value = SimpleNamespace(
        id="b1", status="failed", output_file_id=None, error_file_id=None, errors="invalid"
    )
    with pytest.raises(batch.BatchItemError, match="failed"):
        backend.run([_pending("1", {"model": "gpt"})])


def test_google_backend(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(batch.time, "sleep", lambda _s: None)
    state = SimpleNamespace(value="JOB_STATE_SUCCEEDED")
    responses = [
        SimpleNamespace(metadata={"key": "1"}, error=None, response="r1"),
        SimpleNamespace(metadata=None, error="quota", response=None),
    ]
    finished = SimpleNamespace(name="j1", state=state, dest=SimpleNamespace(inlined_responses=responses))
    batches = SimpleNamespace(
        create=Mock(return_value=SimpleNamespace(name="j1", state="JOB_STATE_PENDING")),
        get=Mock(return_value=finished),
    )
    backend = batch._GoogleBackend(SimpleNamespace(Client=SimpleNamespace(batches=batches)), poll_interval=0)
    params = {"model": "gemini", "contents": ["c"], "config": {"max_output_tokens": 5}}

    out = backend.run([_pending("1", params), _pending("2", params)])

    src = batches.create.call_args.kwargs["src"]
    assert batches.create.call_args.kwargs["model"] == "gemini"
    assert src[0] == {"contents": ["c"], "config": {"max_output_tokens": 5}, "metadata": {"key": "1"}}
    assert out["1"] == "r1"
    assert isinstance(out["2"], batch.BatchItemError)

    batches.get.return_value = SimpleNamespace(name="j1", state=state, dest=None, error="failed")
    with pytest.raises(batch.BatchItemError, match="no results"):
        backend.run([_pending("1", params)])


def test_evaluate_resource_uses_batching_caller(monkeypatch: pytest.MonkeyPatch) -> None:
    batching = Mock(side_effect=lambda name: f"batching:{name}")
    live = Mock(side_effect=lambda name: f"live:{name}")
    monkeypatch.setattr(base_scorer, "get_batching_caller", batching)
    monkeypatch.setattr(base_scorer, "get_caller", live)

    for flag in (True, False):
        base_scorer.evaluate_resource(
            "x.pdf", resource_type="storybook", criteria_loader=dict, model_name="m", batch=flag
        )

    batching.assert_called_once_with("m")
    live.assert_called_once_with("m")


def test_evaluate_batch_runs_pairs_concurrently_in_batch_mode(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    for name in ("a.pdf", "b.pdf"):
        (tmp_path / name).write_bytes(b"%PDF")
    calls: list[dict] = []

    def fake_evaluate_one(**kwargs):
        calls.append(kwargs)
        success = kwargs["pdf_path"].name == "a.pdf"
        return runner.EvaluationOutcome(
            success=success, output_path=tmp_path / "o.json", payload={"error_type": "X"}
        )

    monkeypatch.setattr(runner, "evaluate_one", fake_evaluate_one)

    stats = runner.evaluate_batch(
        input_dir=tmp_path,
        models=["m1", "m2"],
        material_type="storybook",
        output_dir=tmp_path / "out",
        glob_pattern="*.pdf",
        verbose=False,
        overwrite=False,
        batch=True,
    )

    assert len(calls) == 4 and all(c["batch"] is True for c in calls)
    assert stats == {m: {"success": 1, "failed": 1, "skipped": 0} for m in ("m1", "m2")}
    assert "Batch mode: submitting 4 evaluations" in capsys.readouterr().out
