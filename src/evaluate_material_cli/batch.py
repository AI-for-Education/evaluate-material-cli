"""Optional provider batch-API execution for LLM calls (about half the cost of live calls).

``BatchingCaller`` wraps an fdllm ``LLMCaller`` and exposes the same blocking ``call()``.
Requests made from any thread are queued; once the queue has been quiet for
``flush_after`` seconds (or a size limit is reached) they are submitted together as one
provider batch. Each ``call()`` blocks until its result is back, so the existing
thread-pool, retry and parsing code works unchanged.

Request bodies come from ``caller._proc_call_args`` and responses are decoded with
``caller.format_output``, so prompts and parsing are identical to live mode.

Supported: Anthropic (Message Batches), OpenAI (Batch API, chat completions) and
Google GenAI (Gemini batch mode, inline requests).
"""

from __future__ import annotations

import json
import logging
import threading
import time
import uuid
from concurrent.futures import Future
from dataclasses import dataclass, field
from typing import Any

from fdllm.llmtypes import LLMCaller, LLMMessage
from pydantic import BaseModel

logger = logging.getLogger(__name__)

DEFAULT_FLUSH_AFTER = 10.0  # seconds without new requests before a batch is submitted
DEFAULT_POLL_INTERVAL = 30.0  # seconds between batch status checks
DEFAULT_MAX_REQUESTS = 5_000
# Below Anthropic's 256 MB, OpenAI's 200 MB and Gemini's 20 MB inline-request limits.
DEFAULT_MAX_BYTES = {"anthropic": 200_000_000, "openai": 180_000_000, "google": 18_000_000}


class BatchItemError(RuntimeError):
    """A single request in a provider batch did not succeed."""


@dataclass
class _Pending:
    custom_id: str
    params: dict[str, Any]
    size: int
    future: Future = field(default_factory=Future)


# --------------------------------------------------------------------------------------
# Provider backends: run(requests) -> {custom_id: raw provider response | Exception}
# --------------------------------------------------------------------------------------


def _client_of(caller: LLMCaller) -> Any:
    client = getattr(caller, "Client", None)
    # fdllm's OpenAI caller does not keep the client; recover it from the bound method.
    return client if client is not None else caller.Func.__self__._client


class _AnthropicBackend:
    name = "anthropic"

    def __init__(self, caller: LLMCaller, poll_interval: float):
        self.client = _client_of(caller)
        self.poll_interval = poll_interval

    def run(self, requests: list[_Pending]) -> dict[str, Any]:
        batches = self.client.beta.messages.batches
        batch = batches.create(requests=[{"custom_id": r.custom_id, "params": r.params} for r in requests])
        logger.info("Anthropic batch %s submitted (%d requests)", batch.id, len(requests))
        while batch.processing_status != "ended":
            time.sleep(self.poll_interval)
            batch = batches.retrieve(batch.id)
        out: dict[str, Any] = {}
        for item in batches.results(batch.id):
            result = item.result
            if result.type == "succeeded":
                out[item.custom_id] = result.message
            else:
                out[item.custom_id] = BatchItemError(f"{result.type}: {getattr(result, 'error', '')}")
        return out


class _OpenAIBackend:
    name = "openai"
    endpoint = "/v1/chat/completions"
    pending_states = {"validating", "in_progress", "finalizing", "cancelling"}

    def __init__(self, caller: LLMCaller, poll_interval: float):
        self.client = _client_of(caller)
        self.poll_interval = poll_interval

    def run(self, requests: list[_Pending]) -> dict[str, Any]:
        from openai.types.chat import ChatCompletion

        lines = []
        for r in requests:
            body = dict(r.params)
            body.update(body.pop("extra_body", None) or {})
            row = {"custom_id": r.custom_id, "method": "POST", "url": self.endpoint, "body": body}
            lines.append(json.dumps(row))
        upload = self.client.files.create(
            file=("batch.jsonl", "\n".join(lines).encode("utf-8")), purpose="batch"
        )
        batch = self.client.batches.create(
            input_file_id=upload.id, endpoint=self.endpoint, completion_window="24h"
        )
        logger.info("OpenAI batch %s submitted (%d requests)", batch.id, len(requests))
        while batch.status in self.pending_states:
            time.sleep(self.poll_interval)
            batch = self.client.batches.retrieve(batch.id)

        out: dict[str, Any] = {}
        for file_id in (batch.output_file_id, batch.error_file_id):
            if not file_id:
                continue
            for line in self.client.files.content(file_id).text.splitlines():
                if not line.strip():
                    continue
                row = json.loads(line)
                response = row.get("response") or {}
                if response.get("status_code") == 200:
                    out[row["custom_id"]] = ChatCompletion.model_validate(response["body"])
                else:
                    out[row["custom_id"]] = BatchItemError(
                        f"status {response.get('status_code')}: {row.get('error') or response.get('body')}"
                    )
        if not out:
            raise BatchItemError(
                f"OpenAI batch {batch.id} ended with status {batch.status!r}: {batch.errors}"
            )
        return out


class _GoogleBackend:
    name = "google"
    terminal_states = {
        "JOB_STATE_SUCCEEDED",
        "JOB_STATE_PARTIALLY_SUCCEEDED",
        "JOB_STATE_FAILED",
        "JOB_STATE_CANCELLED",
        "JOB_STATE_EXPIRED",
    }

    def __init__(self, caller: LLMCaller, poll_interval: float):
        self.client = _client_of(caller)
        self.poll_interval = poll_interval

    def run(self, requests: list[_Pending]) -> dict[str, Any]:
        model = requests[0].params["model"]
        src = [
            {
                "contents": r.params["contents"],
                "config": r.params.get("config"),
                "metadata": {"key": r.custom_id},
            }
            for r in requests
        ]
        job = self.client.batches.create(model=model, src=src)
        logger.info("Gemini batch %s submitted (%d requests)", job.name, len(requests))
        while getattr(job.state, "value", job.state) not in self.terminal_states:
            time.sleep(self.poll_interval)
            job = self.client.batches.get(name=job.name)

        responses = (job.dest.inlined_responses if job.dest else None) or []
        if not responses:
            raise BatchItemError(f"Gemini batch {job.name} ended in {job.state} with no results: {job.error}")
        out: dict[str, Any] = {}
        for index, item in enumerate(responses):
            # Responses keep request order; metadata is used when the API echoes it back.
            key = (item.metadata or {}).get("key") or requests[index].custom_id
            out[key] = BatchItemError(str(item.error)) if item.error else item.response
        return out


_BACKENDS = {
    "ClaudeCaller": _AnthropicBackend,
    "OpenAICaller": _OpenAIBackend,
    "GoogleGenAICaller": _GoogleBackend,
}


def supports_batch(caller: LLMCaller) -> bool:
    return type(caller).__name__ in _BACKENDS


# --------------------------------------------------------------------------------------
# Caller wrapper
# --------------------------------------------------------------------------------------


class BatchingCaller:
    """Drop-in replacement for ``LLMCaller.call`` that routes requests through a batch API."""

    def __init__(
        self,
        caller: LLMCaller,
        *,
        flush_after: float = DEFAULT_FLUSH_AFTER,
        poll_interval: float = DEFAULT_POLL_INTERVAL,
        max_requests: int = DEFAULT_MAX_REQUESTS,
        max_bytes: int | None = None,
        backend: Any = None,
    ):
        caller_type = type(caller).__name__
        if backend is None:
            if caller_type not in _BACKENDS:
                raise ValueError(
                    f"Batch mode is not supported for {caller_type}; supported: {', '.join(_BACKENDS)}"
                )
            backend = _BACKENDS[caller_type](caller, poll_interval)
        self._caller = caller
        self._backend = backend
        self._flush_after = flush_after
        self._max_requests = max_requests
        self._max_bytes = max_bytes or DEFAULT_MAX_BYTES.get(getattr(backend, "name", ""), 18_000_000)
        self._pending: list[_Pending] = []
        self._pending_bytes = 0
        self._last_enqueue = 0.0
        self._cond = threading.Condition()
        self._flusher: threading.Thread | None = None

    def __getattr__(self, name: str) -> Any:
        # Expose the wrapped caller's attributes (Model, Token_Window, ...).
        return getattr(self._caller, name)

    def call(
        self,
        messages: list[LLMMessage] | LLMMessage,
        max_tokens: int | None = None,
        response_schema: type[BaseModel] | None = None,
        **kwargs: Any,
    ) -> LLMMessage:
        params = self._caller._proc_call_args(messages, max_tokens, response_schema, **kwargs)
        pending = _Pending(
            custom_id=uuid.uuid4().hex,
            params=params,
            size=len(json.dumps(params, default=str)),
        )
        with self._cond:
            self._pending.append(pending)
            self._pending_bytes += pending.size
            self._last_enqueue = time.monotonic()
            if self._flusher is None or not self._flusher.is_alive():
                self._flusher = threading.Thread(target=self._flush_loop, name="batch-flusher", daemon=True)
                self._flusher.start()
            self._cond.notify_all()

        raw = pending.future.result()
        return self._caller.format_output(raw, response_schema=response_schema)

    def _full(self) -> bool:
        return len(self._pending) >= self._max_requests or self._pending_bytes >= self._max_bytes

    def _flush_loop(self) -> None:
        while True:
            with self._cond:
                while not self._pending:
                    self._cond.wait()
                # Debounce: wait until no request has arrived for flush_after seconds.
                while not self._full():
                    remaining = self._last_enqueue + self._flush_after - time.monotonic()
                    if remaining <= 0:
                        break
                    self._cond.wait(remaining)
                batch, size = [], 0
                while self._pending and len(batch) < self._max_requests:
                    if batch and size + self._pending[0].size > self._max_bytes:
                        break
                    item = self._pending.pop(0)
                    batch.append(item)
                    size += item.size
                self._pending_bytes -= size
            threading.Thread(target=self._run_batch, args=(batch,), name="batch-runner", daemon=True).start()

    def _run_batch(self, batch: list[_Pending]) -> None:
        try:
            results = self._backend.run(batch)
        except Exception as exc:
            logger.exception("Batch of %d requests failed", len(batch))
            for item in batch:
                item.future.set_exception(exc)
            return
        for item in batch:
            result = results.get(item.custom_id)
            if result is None:
                item.future.set_exception(BatchItemError(f"No result returned for request {item.custom_id}"))
            elif isinstance(result, Exception):
                item.future.set_exception(result)
            else:
                item.future.set_result(result)


_SHARED_CALLERS: dict[str, BatchingCaller] = {}
_SHARED_LOCK = threading.Lock()


def get_batching_caller(model_name: str) -> BatchingCaller:
    """Return a process-wide ``BatchingCaller`` per model so concurrent evaluations share batches."""
    from fdllm.helpers import get_caller

    with _SHARED_LOCK:
        if model_name not in _SHARED_CALLERS:
            _SHARED_CALLERS[model_name] = BatchingCaller(get_caller(model_name))
        return _SHARED_CALLERS[model_name]
