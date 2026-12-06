import asyncio
import json
import logging
import os
import random
import re
import threading
import time
from collections.abc import Awaitable, Callable, Iterator
from copy import deepcopy
from dataclasses import dataclass, replace
from functools import lru_cache
from inspect import isawaitable
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any, Literal, Protocol, TypeVar, cast, runtime_checkable

import httpx
from pydantic import BaseModel
from pydantic.alias_generators import to_camel

from resume_tailor_harness.agent_trace import record_agent_run
from resume_tailor_harness.career_skills.models import AgentRunMeta
from resume_tailor_harness.config import Settings, get_settings
from resume_tailor_harness.llm_limits import llm_call, retry_after_seconds
from resume_tailor_harness.llm_routing import (
    RouteConfigError,
    effective_mode,
    gemini_antigravity_base_url,
    gemini_antigravity_model_ids,
    provider_sdk_base_url,
    subscription_base_url,
    subscription_key,
)
from resume_tailor_harness.structured_output import (
    StructuredOutputError,
    parse_structured_content,
    retry_prompt,
)
from resume_tailor_harness.provider_registry import (
    PROVIDERS,
    PROVIDER_SPECS,
    provider_spec,
)
from resume_tailor_harness.provider_stream import (
    STREAM_KEY,
    StreamLifecycle,
    anthropic_delta,
    capture_errors,
    gemini_delta,
    responses_delta,
    value,
)
from resume_tailor_harness.sessions.stream import (
    Completed,
    Failed,
    ReasoningDelta,
    Sources,
    StreamEvent,
    TextDelta,
    ToolCompleted,
    ToolStarted,
)

if TYPE_CHECKING:
    from resume_tailor_harness.tenancy.spend import SpendDecision

logger = logging.getLogger(__name__)


class Runner(Protocol):
    """Minimal surface the pipeline expects from an LLM agent."""

    def run(self, prompt: str) -> Any: ...

    async def arun(self, prompt: str) -> Any: ...


@runtime_checkable
class ImageRunner(Protocol):
    """Explicit capability; text-only adapters must never pretend to see images."""

    def run_images(self, prompt: str, images: tuple[bytes, ...]) -> Any: ...

    async def arun_images(self, prompt: str, images: tuple[bytes, ...]) -> Any: ...


def call_with_images(agent: Runner, prompt: str, images: tuple[bytes, ...]) -> Any:
    if not images:
        return agent.run(prompt)
    if not isinstance(agent, ImageRunner):
        raise TypeError(
            "Layout review requires an image-capable reviewer adapter and model"
        )
    return agent.run_images(prompt, images)


def _image_kwargs(images: tuple[bytes, ...]) -> dict[str, Any]:
    if not images:
        return {}
    from agno.media import Image

    return {"images": [Image(content=png, mime_type="image/png") for png in images]}


class _ModelWithAsyncClient(Protocol):
    async_client: Any | None
    client: Any | None


# Failures worth retrying: rate limits, overload, timeouts, dropped connections.
# Matched by status code and class name so no provider SDK is imported here
# (the same lazy-import rule build_model follows).
_TRANSIENT_STATUS = {408, 409, 429, 500, 502, 503, 504, 529}
_TRANSIENT_STREAM_CODES = {
    "server_error",
    "rate_limit_exceeded",
    "overloaded_error",
    "gateway_concurrency_limit",
    "slow_down",
    "server_is_overloaded",
}
_TRANSIENT_NAMES = {
    "APIConnectionError",
    "APITimeoutError",
    "ConnectError",
    "ConnectTimeout",
    "InternalServerError",
    "OverloadedError",
    "PoolTimeout",
    "RateLimitError",
    "ReadTimeout",
    "RemoteProtocolError",
    "ServiceUnavailableError",
    "TimeoutException",
    "WriteTimeout",
}


class _UnparsedRetry(Exception):
    """Internal signal: a structured run came back unparsed and may be retried.

    Never escapes ``AgentRunner``; the last response is returned instead so the
    call site's ``expect_schema`` raises its own rich diagnostic.
    """

    def __init__(self, response: Any, reason: str) -> None:
        super().__init__("agent returned unparsed structured output")
        self.response = response
        self.reason = reason


class _StreamFailure(Exception):
    def __init__(self, event: Failed, retryable: bool = False):
        super().__init__(event.message)
        self.event = event
        self.retryable = retryable


def _structured_content(response: Any) -> Any:
    """Read the final assistant body before Agno's permissive JSON repairs.

    Agno may merge multiple documents or overwrite duplicate keys when it
    creates RunOutput.content. Messages retain the original provider text.
    Only inspect the final assistant message, never earlier tool turns.
    """
    for message in reversed(getattr(response, "messages", None) or []):
        if value(message, "role") == "assistant":
            content = value(message, "content")
            if isinstance(content, str):
                return content
            break
    return getattr(response, "content", None)


def _recover_structured_output(agent: Any, response: Any) -> None:
    status = getattr(response, "status", None)
    status = getattr(status, "value", status)
    if status is not None and str(status).lower() != "completed":
        # Agno also returns error text as content for rejected requests. It is
        # not generated output to repair; keep the original status/diagnostic
        # for expect_schema instead of replaying a permanent provider failure.
        return
    schema = getattr(agent, "output_schema", None)
    if not (isinstance(schema, type) and issubclass(schema, BaseModel)):
        return
    try:
        if _incomplete_detail(response) is not None:
            raise StructuredOutputError(
                "provider stopped before completing the response"
            )
        parsed = parse_structured_content(_structured_content(response), schema)
    except StructuredOutputError as exc:
        # Per-response metadata is safe when one agent serves concurrent jobs.
        previous = getattr(response, "model_provider_data", None)
        data = dict(previous) if isinstance(previous, dict) else {}
        data["structured_output_error"] = str(exc)
        response.model_provider_data = data
        raise _UnparsedRetry(response, str(exc)) from exc
    response.content = parsed
    if hasattr(response, "content_type"):
        response.content_type = agent.output_schema.__name__


def _retry_delay(settings: Settings, attempt: int, error: Any = None) -> float:
    delay = settings.llm_retry_delay * (2**attempt)
    return max(delay + random.uniform(0, delay * 0.25), retry_after_seconds(error) or 0)


def _raise_spend_denial(errors: list[Exception]) -> None:
    """Preserve admission denials that Agno reduced to a failed run's text."""
    from resume_tailor_harness.tenancy.limits import (
        BudgetExceededError,
        CostRateUnavailableError,
    )
    from resume_tailor_harness.tenancy.quotas import (
        CostQuotaExceededError,
        GlobalCostQuotaExceededError,
    )

    for error in reversed(errors):
        if isinstance(
            error,
            (
                BudgetExceededError,
                CostRateUnavailableError,
                CostQuotaExceededError,
                GlobalCostQuotaExceededError,
            ),
        ):
            raise error


def is_transient(exc: BaseException) -> bool:
    """Whether an LLM-call failure is worth retrying.

    Auth, schema, and parse failures are deterministic — retrying them burns
    llm_retries x tokens for the same answer — so anything unrecognized is
    treated as permanent.
    """
    seen: set[int] = set()
    error: BaseException | None = exc
    while error is not None and id(error) not in seen:
        seen.add(id(error))
        status = getattr(error, "status_code", None)
        if isinstance(status, int):
            return status in _TRANSIENT_STATUS
        if any(klass.__name__ in _TRANSIENT_NAMES for klass in type(error).__mro__):
            return True
        error = error.__cause__ or error.__context__
    return False


def _agent_model_id(agent: Any) -> str:
    """The provider-prefixed model id an agent's model represents.

    Legacy Claude IDs stay bare. A namespaced Claude ID that would be split
    incorrectly gets an explicit Anthropic prefix.
    """
    model = getattr(agent, "model", None)
    if model is None:
        return str(getattr(agent, "model_id", "") or "")
    name = str(getattr(model, "id", "") or "")
    if not name:
        return ""
    provider_value = getattr(model, "provider", None)
    get_provider = getattr(model, "get_provider", None)
    if not provider_value and callable(get_provider):
        provider_value = get_provider()
    from resume_tailor_harness.tenancy.costs import normalize_provider

    provider = normalize_provider(str(provider_value or ""))
    return _provider_model_id(provider, name) if provider else name


def record_call(agent: Any, response: Any) -> None:
    """Forward to the usage recorder through its module.

    Imported by attribute rather than by name so a test (or the perf harness)
    that patches ``tenancy.usage.record_call`` is honoured here too — binding
    the function at import time would silently bypass every such patch.
    """
    from resume_tailor_harness.tenancy import usage

    usage.record_call(agent, response)


class AgentRunner:
    """Adapter that narrows third-party agent APIs to ``run`` / ``arun``."""

    def __init__(
        self,
        agent: Any,
        *,
        run_meta: AgentRunMeta | None = None,
        settings: Settings | None = None,
    ) -> None:
        self._agent = agent
        self._run_meta = run_meta
        self.context_stats: dict[str, object] | None = None
        # Persist the shared prompt revision as well as the builder's policy.
        # Legacy runners and the unchanged fact-check gate have no quality block.
        from resume_tailor_harness.prompts.quality import (
            QUALITY_HEADER,
            QUALITY_POLICY_VERSION,
        )

        instructions = getattr(agent, "instructions", None)
        if (
            run_meta is not None
            and isinstance(instructions, (list, tuple))
            and QUALITY_HEADER in instructions
        ):
            suffix = f"+{QUALITY_POLICY_VERSION}"
            if not run_meta.prompt_policy_version.endswith(suffix):
                self._run_meta = run_meta.model_copy(
                    update={
                        "prompt_policy_version": run_meta.prompt_policy_version + suffix
                    }
                )
        self._settings = settings
        # One agno model object is shared by every coroutine in a fan-out, and
        # applying a key nulls its cached clients. The lock plus the in-flight
        # count are what stop a key change from pulling the client out from
        # under a sibling request mid-flight.
        self._key_lock = threading.Condition()
        self._key_waiters: list[
            tuple[asyncio.AbstractEventLoop, asyncio.Future[None]]
        ] = []
        self._inflight = 0
        self._applied_key: str | None = None
        self._applied_base_url: str | None = None
        self._applied_own_key: bool | None = None

    @property
    def agent(self) -> Any:
        """The wrapped provider agent, for per-run system-block binding."""
        return self._agent

    @property
    def run_meta(self) -> AgentRunMeta | None:
        return self._run_meta

    def _enter(
        self,
        settings: Settings,
        *,
        waiter: tuple[asyncio.AbstractEventLoop, asyncio.Future[None]] | None = None,
    ) -> bool:
        """Resolve spend policy, apply the funded key, and count the call in.

        Raises the same budget errors ``enforce_agent_budget`` always raised.
        Must be paired with :meth:`_exit`, but only when it returns.
        """
        from resume_tailor_harness.tenancy.spend import SpendGate

        model = getattr(self._agent, "model", None)
        model_id = _agent_model_id(self._agent)
        if model is None or not model_id:
            with self._key_lock:
                self._inflight += 1
            return True
        decision = SpendGate(settings=self._settings).open(model_id)
        with self._key_lock:
            while self._inflight and (
                (decision.api_key or None) != self._applied_key
                or _endpoint_target(model, decision.provider, decision.sdk_base_url)
                != self._applied_base_url
                or decision.own_key != self._applied_own_key
            ):
                # Existing requests must settle against their actual funding
                # before a new route can relabel this shared model.
                if waiter is not None:
                    # Async callers wait on their loop, leaving the executor
                    # free to settle the calls that will wake them.
                    self._key_waiters.append(waiter)
                    return False
                self._key_lock.wait()
                decision = SpendGate(settings=self._settings).open(model_id)
            self._apply_locked(model, decision)
            self._inflight += 1
            return True

    def _apply_locked(self, model: Any, decision: Any) -> None:
        from resume_tailor_harness.tenancy.context import current_context

        context = current_context()
        key = decision.api_key or None
        target_base_url = _endpoint_target(model, decision.provider, decision.sdk_base_url)
        if (
            key == self._applied_key
            and target_base_url == self._applied_base_url
            and getattr(model, "api_key", None) == key
            and _current_endpoint(model, decision.provider) == target_base_url
            and decision.own_key == self._applied_own_key
        ):
            if context is not None:
                context.selected_model_own_keys[id(model)] = decision.own_key
            return
        if self._inflight:
            raise RuntimeError(
                "cannot change model funding while requests are in flight"
            )
        if context is not None:
            context.selected_model_own_keys[id(model)] = decision.own_key
        model.api_key = key
        _apply_endpoint(model, decision.provider, target_base_url)
        # Agno caches clients after first use. Clearing them makes the next
        # request honor the newly selected credential.
        if hasattr(model, "client"):
            model.client = None
        if hasattr(model, "async_client"):
            model.async_client = None
        self._applied_key = key
        self._applied_base_url = target_base_url
        self._applied_own_key = decision.own_key

    def _exit(self) -> None:
        with self._key_lock:
            self._inflight -= 1
            self._key_lock.notify_all()
            if not self._inflight:
                for loop, future in self._key_waiters:
                    loop.call_soon_threadsafe(self._wake_funding_waiter, future)
                self._key_waiters.clear()

    @staticmethod
    def _wake_funding_waiter(future: asyncio.Future[None]) -> None:
        if not future.done():
            future.set_result(None)

    async def _enter_async(self, settings: Settings) -> None:
        loop = asyncio.get_running_loop()
        while True:
            ready: asyncio.Future[None] = loop.create_future()
            waiter = (loop, ready)
            entering = asyncio.create_task(
                asyncio.to_thread(self._enter, settings, waiter=waiter)
            )
            try:
                try:
                    admitted = await asyncio.shield(entering)
                except asyncio.CancelledError:
                    # Cancellation cannot stop a thread already in the gate.
                    try:
                        admitted = await entering
                    except Exception:
                        pass
                    else:
                        if admitted:
                            self._exit()
                    raise
                if admitted:
                    return
                await ready
            finally:
                ready.cancel()
                with self._key_lock:
                    if waiter in self._key_waiters:
                        self._key_waiters.remove(waiter)

    def run_images(self, prompt: str, images: tuple[bytes, ...]) -> Any:
        return self.run(prompt, images=images)

    async def arun_images(self, prompt: str, images: tuple[bytes, ...]) -> Any:
        return await self.arun(prompt, images=images)

    def run(self, prompt: str, *, images: tuple[bytes, ...] = ()) -> Any:
        settings = self._settings or get_settings()
        attempt_prompt = prompt
        for attempt in range(settings.llm_retries + 1):
            try:
                self._enter(settings)
                try:
                    with capture_errors() as errors:
                        response = self._agent.run(
                            attempt_prompt, **_image_kwargs(images)
                        )
                    if not errors.invocations and _run_failed(response):
                        _raise_spend_denial(errors)
                    record_call(self._agent, response)
                finally:
                    self._exit()
                record_agent_run(self, response, retries=attempt)
                if _run_failed(response):
                    _raise_spend_denial(errors)
                if (
                    errors
                    and _run_failed(response)
                    and is_transient(errors[-1])
                    and attempt < settings.llm_retries
                ):
                    raise errors[-1]
                _recover_structured_output(self._agent, response)
                return response
            except _UnparsedRetry as unparsed:
                if attempt >= settings.llm_retries:
                    return unparsed.response
                logger.warning(
                    "agent structured output invalid (%s); retrying (%d/%d)",
                    unparsed.reason,
                    attempt + 1,
                    settings.llm_retries,
                )
                attempt_prompt = retry_prompt(
                    prompt, self._agent.output_schema.__name__, unparsed.reason
                )
                time.sleep(_retry_delay(settings, attempt))
            except Exception as exc:
                if attempt >= settings.llm_retries or not is_transient(exc):
                    record_agent_run(
                        self, None, retries=attempt, status="error", error=str(exc)
                    )
                    raise
                time.sleep(_retry_delay(settings, attempt, exc))
        raise AssertionError("unreachable")

    async def arun(self, prompt: str, *, images: tuple[bytes, ...] = ()) -> Any:
        settings = self._settings or get_settings()
        attempt_prompt = prompt
        for attempt in range(settings.llm_retries + 1):
            try:
                # Both hops are synchronous SQLite I/O, and one of them can
                # wait on a write lock. On the event loop that the concurrent
                # fan-out shares, that stalls every sibling call in the batch.
                await self._enter_async(settings)
                try:
                    with capture_errors() as errors:
                        response = await self._agent.arun(
                            attempt_prompt, **_image_kwargs(images)
                        )
                    if not errors.invocations and _run_failed(response):
                        _raise_spend_denial(errors)
                    recording = asyncio.create_task(
                        asyncio.to_thread(record_call, self._agent, response)
                    )
                    try:
                        await asyncio.shield(recording)
                    except asyncio.CancelledError:
                        await recording
                        raise
                finally:
                    self._exit()
                record_agent_run(self, response, retries=attempt)
                if _run_failed(response):
                    _raise_spend_denial(errors)
                if (
                    errors
                    and _run_failed(response)
                    and is_transient(errors[-1])
                    and attempt < settings.llm_retries
                ):
                    raise errors[-1]
                _recover_structured_output(self._agent, response)
                return response
            except _UnparsedRetry as unparsed:
                if attempt >= settings.llm_retries:
                    return unparsed.response
                logger.warning(
                    "agent structured output invalid (%s); retrying (%d/%d)",
                    unparsed.reason,
                    attempt + 1,
                    settings.llm_retries,
                )
                attempt_prompt = retry_prompt(
                    prompt, self._agent.output_schema.__name__, unparsed.reason
                )
                await asyncio.sleep(_retry_delay(settings, attempt))
            except Exception as exc:
                if attempt >= settings.llm_retries or not is_transient(exc):
                    record_agent_run(
                        self, None, retries=attempt, status="error", error=str(exc)
                    )
                    raise
                await asyncio.sleep(_retry_delay(settings, attempt, exc))
        raise AssertionError("unreachable")

    def stream(
        self, prompt: str, *, checkpoint: Callable[[], None] | None = None
    ) -> Iterator[StreamEvent]:
        """Yield provider-neutral events, retrying only before visible output."""
        settings = self._settings or get_settings()
        attempt_prompt = prompt
        for attempt in range(settings.llm_retries + 1):
            emitted = False
            raw_stream = None
            captured = None
            accounted = False
            try:
                self._enter(settings)
                try:
                    with capture_errors() as errors:
                        captured = errors
                        if checkpoint is not None:
                            from resume_tailor_harness.stream_execution import (
                                interruptible_stream,
                            )

                            raw_stream = interruptible_stream(
                                self._agent, attempt_prompt, checkpoint, self.aclose
                            )
                        else:
                            raw_stream = self._agent.run(
                                attempt_prompt,
                                stream=True,
                                stream_events=True,
                                yield_run_output=True,
                            )
                        terminal_output: Any | None = None
                        for raw in raw_stream:
                            tag = _stream_event_tag(raw)
                            if tag is None:
                                terminal_output = raw
                                continue
                            for event in _map_stream_event(tag, raw):
                                if isinstance(event, Failed):
                                    _raise_spend_denial(errors)
                                    retryable = (
                                        any(is_transient(error) for error in errors)
                                        or event.code in _TRANSIENT_NAMES
                                        or event.code in _TRANSIENT_STREAM_CODES
                                    )
                                    failure = _StreamFailure(event, retryable)
                                    if errors:
                                        raise failure from errors[-1]
                                    raise failure
                                emitted = True
                                yield event
                    if terminal_output is None:
                        yield Failed(
                            "The model stream ended without a final response.",
                            "MISSING_RUN_OUTPUT",
                        )
                        return
                    if not errors.invocations and _run_failed(terminal_output):
                        _raise_spend_denial(errors)
                    accounted = True
                    record_call(self._agent, terminal_output)
                    if _run_failed(terminal_output):
                        _raise_spend_denial(errors)
                        message = (
                            getattr(terminal_output, "content", None)
                            or "The model reported an error."
                        )
                        failure = Failed(str(message), "RUN_ERROR")
                        if errors and is_transient(errors[-1]):
                            raise _StreamFailure(failure, retryable=True) from errors[
                                -1
                            ]
                        yield failure
                        return
                    if _incomplete_detail(terminal_output):
                        yield Failed(
                            _describe_unparsed(
                                terminal_output,
                                getattr(terminal_output, "content", ""),
                                "The response stopped early",
                            ),
                            "INCOMPLETE_RESPONSE",
                        )
                        return
                    _recover_structured_output(self._agent, terminal_output)
                    record_agent_run(self, terminal_output, retries=attempt)
                    yield Completed(terminal_output)
                    return
                finally:
                    try:
                        close = getattr(raw_stream, "close", None)
                        if close is not None:
                            close()
                    finally:
                        try:
                            if (
                                not accounted
                                and captured is not None
                                and captured.metrics is not None
                            ):
                                from types import SimpleNamespace
                                from uuid import uuid4

                                record_call(
                                    self._agent,
                                    SimpleNamespace(
                                        metrics=captured.metrics,
                                        run_id=f"stream-{uuid4().hex}",
                                    ),
                                )
                        finally:
                            self._exit()
            except Exception as exc:
                if isinstance(exc, _UnparsedRetry):
                    retryable = True
                    failure_event = Failed(exc.reason, "INVALID_STRUCTURED_OUTPUT")
                    attempt_prompt = retry_prompt(
                        prompt, self._agent.output_schema.__name__, exc.reason
                    )
                else:
                    retryable = (
                        exc.retryable
                        if isinstance(exc, _StreamFailure)
                        else is_transient(exc)
                    )
                    failure_event = (
                        exc.event
                        if isinstance(exc, _StreamFailure)
                        else Failed(str(exc), type(exc).__name__)
                    )
                if emitted or attempt >= settings.llm_retries or not retryable:
                    record_agent_run(
                        self, None, retries=attempt, status="error", error=str(exc)
                    )
                    yield failure_event
                    return
                delay = _retry_delay(settings, attempt, exc)
                if checkpoint is None:
                    time.sleep(delay)
                else:
                    deadline = time.monotonic() + delay
                    while time.monotonic() < deadline:
                        checkpoint()
                        time.sleep(min(0.05, max(0, deadline - time.monotonic())))
        raise AssertionError("unreachable")

    async def aclose(self) -> None:
        """Close and detach the SDK's cached async client on its active loop."""
        model = cast(_ModelWithAsyncClient | None, getattr(self._agent, "model", None))
        if model is None:
            return
        client = getattr(model, "async_client", None)
        if client is None:
            # google-genai owns its async transport under the same Client.
            shared_client = getattr(model, "client", None)
            aio = getattr(shared_client, "aio", None)
            if shared_client is not None and aio is not None:
                try:
                    await aio.aclose()
                    shared_client.close()
                finally:
                    if getattr(model, "client", None) is shared_client:
                        model.client = None
            return
        try:
            close = getattr(client, "close", None) or getattr(client, "aclose", None)
            if close is not None:
                result = close()
                if isawaitable(result):
                    await result
        finally:
            if getattr(model, "async_client", None) is client:
                model.async_client = None


def _stream_event_tag(raw: Any) -> str | None:
    """Return Agno's stable event value; a terminal RunOutput has no event."""
    event = getattr(raw, "event", None)
    if event is None:
        return None
    value = getattr(event, "value", event)
    return value if isinstance(value, str) and value else ""


def _stream_preview(value: object, limit: int = 160) -> str:
    text = value if isinstance(value, str) else repr(value)
    compact = " ".join(text.split())
    return compact if len(compact) <= limit else compact[: limit - 1] + "…"


def _map_stream_event(tag: str, raw: Any) -> list[StreamEvent]:
    """Map one pinned-Agno event to zero or more stable application events."""
    if tag in {"RunContent", "RunIntermediateContent"}:
        events: list[StreamEvent] = []
        envelope = value(getattr(raw, "model_provider_data", None), STREAM_KEY, {})
        for row in value(envelope, "events", []):
            payload = row["v"]
            if row["t"] == "failed":
                events.append(Failed(payload["message"], payload["code"]))
            elif row["t"] == "tool_started":
                events.append(
                    ToolStarted(
                        payload["callId"], payload["name"], payload["argsPreview"]
                    )
                )
            elif row["t"] == "tool_completed":
                events.append(
                    ToolCompleted(
                        payload["callId"],
                        payload["name"],
                        payload["resultPreview"],
                        payload["ok"],
                    )
                )
        reasoning = getattr(raw, "reasoning_content", None)
        content = getattr(raw, "content", None)
        # A provider adapter that hands back the visible answer as "reasoning"
        # is not giving us reasoning. Forwarding the echo alternates the two
        # event kinds on every delta, which flushes the sink per token and
        # splits the reply into one disclosure plus one markdown block per
        # token. `build_model` stops OpenAI producing the echo in the first
        # place; this keeps the seam honest for any provider that does.
        if isinstance(reasoning, str) and reasoning and reasoning != content:
            events.append(ReasoningDelta(reasoning))
        if isinstance(content, str) and content:
            events.append(TextDelta(content))
        from urllib.parse import urlsplit

        sources = []
        for citation in value(getattr(raw, "citations", None), "urls", []) or []:
            url = value(citation, "url")
            if not isinstance(url, str):
                continue
            try:
                parsed = urlsplit(url)
                safe = (
                    parsed.scheme in {"https", "http"}
                    and bool(parsed.hostname)
                    and not parsed.username
                    and not parsed.password
                )
            except ValueError:
                safe = False
            if safe:
                sources.append((url, str(value(citation, "title") or url)))
        if sources:
            events.append(Sources(tuple(dict.fromkeys(sources))))
        return events
    if tag == "ReasoningContentDelta":
        content = getattr(raw, "reasoning_content", None) or getattr(raw, "content", "")
        return [ReasoningDelta(content)] if isinstance(content, str) and content else []
    if tag == "ToolCallStarted":
        tool = getattr(raw, "tool", None)
        name = str(getattr(tool, "tool_name", "") or "tool")
        call_id = str(getattr(tool, "tool_call_id", "") or name)
        return [
            ToolStarted(call_id, name, _stream_preview(getattr(tool, "tool_args", "")))
        ]
    if tag in {"ToolCallCompleted", "ToolCallError"}:
        tool = getattr(raw, "tool", None)
        name = str(getattr(tool, "tool_name", "") or "tool")
        call_id = str(getattr(tool, "tool_call_id", "") or name)
        error = getattr(raw, "error", None) or getattr(tool, "tool_call_error", None)
        ok = tag == "ToolCallCompleted" and not error
        result = error if isinstance(error, str) else getattr(tool, "result", "")
        return [ToolCompleted(call_id, name, _stream_preview(result), ok)]
    if tag == "RunError":
        message = getattr(raw, "content", None) or "The model reported an error."
        code = getattr(raw, "error_type", None) or "RunError"
        return [Failed(str(message), str(code))]
    if tag == "RunCancelled":
        message = getattr(raw, "reason", None) or "cancelled"
        return [Failed(str(message), "CANCELLED")]
    return []


async def aclose_runner(runner: Any) -> None:
    """Close a runner when it exposes async lifecycle ownership."""
    close = getattr(runner, "aclose", None)
    if close is None:
        return
    result = close()
    if isawaitable(result):
        await result


_T = TypeVar("_T")


async def run_with_cleanup(operation: Awaitable[_T], *runners: Any) -> _T:
    """Await an operation, then close its unique runners before loop shutdown."""
    try:
        return await operation
    finally:
        seen: set[int] = set()
        for runner in runners:
            identity = id(runner)
            if identity in seen:
                continue
            seen.add(identity)
            try:
                await aclose_runner(runner)
            except Exception:
                logger.warning("Failed to close LLM runner", exc_info=True)


_SchemaT = TypeVar("_SchemaT", bound=BaseModel)

# Enough head to identify the shape, enough tail to see where it stopped.
_PREVIEW_HEAD = 600
_PREVIEW_TAIL = 400


class UnparsedAgentOutput(TypeError):
    """An agent returned raw content instead of the schema it was asked for.

    agno leaves ``RunOutput.content`` as the raw ``str`` whenever it cannot
    coerce a response into ``output_schema``, so this is the only signal that a
    structured call failed. It subclasses ``TypeError`` because that is what
    every call site raised before, and it carries the diagnostics that separate
    a truncated response from a refusal or a rejected schema -- none of which
    are recoverable from the type name alone, and none of which agno's Gemini
    adapter reports (it discards ``finish_reason`` unless a function call was
    malformed).
    """


class AgentRunFailed(UnparsedAgentOutput):
    """An errored run, compatible with existing unusable-output handlers."""


#: Where a provider adapter records "this response did not finish". Rides
#: agno's own ``ModelResponse.provider_data``, which ``agent/_response.py``
#: copies onto ``RunOutput.model_provider_data`` -- the only channel that
#: survives from the model adapter to the ``expect_*`` seams without either
#: mutating the shared model object (one agno model serves every coroutine in a
#: concurrent batch) or raising, which agno's ``invoke`` would rewrap as a
#: ``ModelProviderError`` and hide from callers that catch ``UnparsedAgentOutput``.
INCOMPLETE_KEY = "resume_tailor_harness_incomplete"


def _incomplete_detail(result: Any) -> dict[str, Any] | None:
    """The truncation record a provider adapter left on this run, if any."""
    data = getattr(result, "model_provider_data", None)
    if not isinstance(data, dict):
        return None
    detail = data.get(INCOMPLETE_KEY)
    return detail if isinstance(detail, dict) else None


def _preview(text: str) -> str:
    """Head + tail of ``text``.

    The tail is the diagnostic: a response cut off by an output-token ceiling
    ends mid-JSON, which a head-only preview would hide entirely.
    """
    if len(text) <= _PREVIEW_HEAD + _PREVIEW_TAIL:
        return text
    elided = len(text) - _PREVIEW_HEAD - _PREVIEW_TAIL
    return (
        f"{text[:_PREVIEW_HEAD]}"
        f" ... <{elided} chars elided> ... "
        f"{text[-_PREVIEW_TAIL:]}"
    )


def _describe_unparsed(result: Any, content: Any, headline: str) -> str:
    """Build the failure message, reading every field defensively.

    ``RunOutput``'s shape drifts between agno versions, so a missing attribute
    must degrade the report rather than raise over the failure it describes.
    Shared by ``expect_schema`` and ``expect_text`` so both failures carry the
    same model/status/token diagnostics.
    """
    fields = [headline]
    provider = getattr(result, "model_provider", None)
    model = getattr(result, "model", None)
    if provider or model:
        fields.append(f"model={provider or '?'}:{model or '?'}")
    status = getattr(result, "status", None)
    if status is not None:
        fields.append(f"status={getattr(status, 'value', status)}")
    # The one fact that separates a truncation from a refusal or a rejected
    # request -- all three of which otherwise read as "got str". Providers report
    # a finished-but-incomplete response as a *success*, so `status` above says
    # `completed` and only this names the ceiling that stopped generation.
    incomplete = _incomplete_detail(result)
    if incomplete is not None:
        fields.append(
            f"cut off: reason={incomplete.get('reason') or '?'} "
            f"ceiling={incomplete.get('ceiling') or '?'}"
        )
    data = getattr(result, "model_provider_data", None)
    if isinstance(data, dict) and data.get("structured_output_error"):
        fields.append(f"JSON: {data['structured_output_error']}")
    metrics = getattr(result, "metrics", None)
    if metrics is not None:
        # reasoning tokens are how we tell whether provider-side thinking was
        # actually disabled, and output tokens whether a ceiling was reached.
        fields.append(
            f"tokens: in={getattr(metrics, 'input_tokens', 0)} "
            f"out={getattr(metrics, 'output_tokens', 0)} "
            f"reasoning={getattr(metrics, 'reasoning_tokens', 0)}"
        )
    if isinstance(content, str):
        fields.append(f"chars={len(content)}")
        return "; ".join(fields) + f"\ncontent: {_preview(content)}"
    return "; ".join(fields)


def expect_schema(result: Any, schema: type[_SchemaT], *, source: str) -> _SchemaT:
    """Return ``result.content`` as ``schema``, or raise saying why it is not.

    The single seam every structured-output call site should use, so a parse
    failure is diagnosable from the error alone instead of needing a redeploy.
    """
    _raise_failed_run(result, source=source)
    content = getattr(result, "content", None)
    data = getattr(result, "model_provider_data", None)
    if (
        isinstance(content, schema)
        and _incomplete_detail(result) is None
        and not (isinstance(data, dict) and data.get("structured_output_error"))
    ):
        return content
    headline = (
        f"Expected {schema.__name__} from {source} agent, got {type(content).__name__}"
    )
    raise UnparsedAgentOutput(_describe_unparsed(result, content, headline))


def _run_failed(result: Any) -> bool:
    """Whether agno marked this run as errored.

    Read defensively and by value: ``status`` is a ``str`` Enum whose member
    set drifts between agno versions, and a missing attribute must not be
    mistaken for a failure.
    """
    status = getattr(result, "status", None)
    return str(getattr(status, "value", status) or "").casefold() == "error"


def _raise_failed_run(result: Any, *, source: str) -> None:
    if not _run_failed(result):
        return
    content = getattr(result, "content", None)
    headline = f"The {source} agent run failed"
    if isinstance(content, str) and content.lstrip().startswith("{"):
        try:
            error = value(json.loads(content), "error")
        except (ValueError, RecursionError):
            error = None
        message = value(error, "message")
        if (
            value(error, "code") == 404
            and value(error, "status") == "NOT_FOUND"
            and isinstance(message, str)
            and message.endswith("is not supported by any configured account in this group")
        ):
            headline = (
                f"The {source} agent could not use the selected model (HTTP 404). "
                f"{_preview(message)}. Choose a model supported by the active Sub2API "
                "group or configure a group account that serves the selected model."
            )
            content = None
    raise AgentRunFailed(_describe_unparsed(result, content, headline))


def expect_text(result: Any, *, source: str) -> str:
    """Return ``result.content`` as usable prose, or raise saying why it is not.

    The plain-text counterpart to ``expect_schema``, and it exists for the same
    reason: **agno does not raise when a provider rejects a request.** It logs,
    sets ``RunOutput.status`` to ``ERROR``, and -- because ``content`` was still
    ``None`` -- assigns the provider's error body to ``content`` as a plain
    ``str``. A structured call site notices, because an error body is not the
    schema. A free-text one cannot tell an error body from a real answer.

    That gap is how a hard 400 ("Function tools with reasoning_effort are not
    supported for gpt-5.6-terra in /v1/chat/completions") reached the coach's
    formatter dressed as coach notes, and surfaced two layers downstream as the
    nonsensical ``TurnRejected: opening turn proposed no topics`` -- in a
    different file, with a message that never mentions the provider.

    Blank prose is rejected too: it is as unusable to a downstream formatter as
    an error body, and silently formatting it produces the same empty agenda.

    Truncated prose is the third case, and the one this seam used to wave
    through: a structured call notices a response cut off at the output-token
    ceiling (half a JSON body parses as nothing), but half a *sentence* is a
    non-empty ``str`` on a run the provider reports as successful. It passed
    both checks above and reached the caller as a whole answer.
    """
    _raise_failed_run(result, source=source)
    content = getattr(result, "content", None)
    truncated = _incomplete_detail(result) is not None
    if (
        not truncated
        and isinstance(content, str)
        and content.strip()
    ):
        return content
    if truncated:
        reason = "cut off before finishing"
    else:
        reason = "no usable text"
    headline = (
        f"Expected prose from {source} agent, got {type(content).__name__} ({reason})"
    )
    raise UnparsedAgentOutput(_describe_unparsed(result, content, headline))


@dataclass(frozen=True)
class ModelCatalogEntry:
    """One selectable model id in the cheap/mid/premium tier pickers."""

    id: str
    label: str
    reasoning_efforts: tuple[str, ...] = ()


# Curated model choices per provider for the tier pickers, so a UI can offer a
# closed dropdown instead of free text a user could mistype. Ids follow the
# same ``provider:model`` convention as everywhere else in this module — bare
# ids are Anthropic. Update this list as providers ship new models.
MODEL_CATALOG: dict[str, list[ModelCatalogEntry]] = {
    "anthropic": [
        ModelCatalogEntry(
            "claude-sonnet-5-5",
            "Claude Sonnet 5.5",
            ("low", "medium", "high", "xhigh", "max"),
        ),
        ModelCatalogEntry(
            "claude-opus-5-5",
            "Claude Opus 5.5",
            ("low", "medium", "high", "xhigh", "max"),
        ),
        ModelCatalogEntry(
            "claude-haiku-5-5",
            "Claude Haiku 5.5",
            ("low", "medium", "high", "xhigh", "max"),
        ),
        ModelCatalogEntry("claude-haiku-4-5", "Claude Haiku 4.5"),
        ModelCatalogEntry(
            "claude-sonnet-5",
            "Claude Sonnet 5",
            ("low", "medium", "high", "xhigh", "max"),
        ),
        ModelCatalogEntry(
            "claude-opus-4-8",
            "Claude Opus 4.8",
            ("low", "medium", "high", "xhigh", "max"),
        ),
        ModelCatalogEntry(
            "claude-opus-5", "Claude Opus 5", ("low", "medium", "high", "xhigh", "max")
        ),
    ],
    "openai": [
        ModelCatalogEntry(
            "openai:gpt-6.2-sol",
            "GPT-6.2 Sol",
            ("low", "medium", "high", "xhigh", "max"),
        ),
        ModelCatalogEntry(
            "openai:gpt-6.2-astra",
            "GPT-6.2 Astra",
            ("low", "medium", "high", "xhigh", "max"),
        ),
        ModelCatalogEntry(
            "openai:gpt-6.1-terra",
            "GPT-6.1 Terra",
            ("none", "low", "medium", "high", "xhigh", "max"),
        ),
        # GPT-6.1 Sol rejects `none` and `minimal`; low still allows reasoning.
        ModelCatalogEntry(
            "openai:gpt-6.1-sol",
            "GPT-6.1 Sol",
            ("low", "medium", "high", "xhigh", "max"),
        ),
        # Astra does not accept `none`. Its lowest supported effort is therefore
        # the non-reasoning bound; it is not an off switch like GPT-5.6's `none`.
        ModelCatalogEntry(
            "openai:gpt-6-astra",
            "GPT-6 Astra",
            ("low", "medium", "high", "xhigh", "max"),
        ),
        ModelCatalogEntry(
            "openai:gpt-6-sol",
            "GPT-6 Sol",
            ("none", "low", "medium", "high", "xhigh", "max"),
        ),
        ModelCatalogEntry(
            "openai:gpt-6-luna",
            "GPT-6 Luna",
            ("none", "low", "medium", "high", "xhigh", "max"),
        ),
        ModelCatalogEntry(
            "openai:gpt-5.6-luna",
            "GPT-5.6 Luna",
            ("none", "low", "medium", "high", "xhigh", "max"),
        ),
        ModelCatalogEntry(
            "openai:gpt-5.6-terra",
            "GPT-5.6 Terra",
            ("none", "low", "medium", "high", "xhigh", "max"),
        ),
        ModelCatalogEntry(
            "openai:gpt-5.6-sol",
            "GPT-5.6 Sol",
            ("none", "low", "medium", "high", "xhigh", "max"),
        ),
        ModelCatalogEntry(
            "openai:gpt-5.5-pro",
            "GPT-5.5 Pro",
            ("medium", "high", "xhigh"),
        ),
        ModelCatalogEntry(
            "openai:gpt-5.5",
            "GPT-5.5",
            ("none", "low", "medium", "high", "xhigh"),
        ),
        ModelCatalogEntry(
            "openai:gpt-5.4-mini",
            "GPT-5.4 Mini",
            ("none", "low", "medium", "high", "xhigh"),
        ),
    ],
    "gemini": [
        ModelCatalogEntry(
            "gemini:gemini-4-hydrogen",
            "Gemini 4 Hydrogen",
            ("low", "medium", "high", "xhigh"),
        ),
        ModelCatalogEntry(
            "gemini:gemini-4-neon",
            "Gemini 4 Neon",
            ("low", "medium", "high", "xhigh"),
        ),
        ModelCatalogEntry(
            "gemini:gemini-4-carbon",
            "Gemini 4 Carbon",
            ("low", "medium", "high"),
        ),
        ModelCatalogEntry(
            "gemini:gemini-4-argon",
            "Gemini 4 Argon",
            ("low", "medium", "high"),
        ),
        # 3.8 and 3.7 Flash both reject `minimal`: their documented levels are
        # low/medium/high only (default medium, thinking always on). The tuple
        # is the whole guard: `_reasoning_effort_for` can only
        # return "minimal" for an effort that is *in* this tuple, and
        # `build_model`'s non-reasoning Gemini-3 branch bounds at "low", which
        # both snapshots accept. So no generation check is needed here.
        ModelCatalogEntry(
            "gemini:gemini-3.8-flash",
            "Gemini 3.8 Flash",
            ("low", "medium", "high"),
        ),
        ModelCatalogEntry(
            "gemini:gemini-3.7-flash",
            "Gemini 3.7 Flash",
            ("low", "medium", "high"),
        ),
        ModelCatalogEntry(
            "gemini:gemini-3.5-flash-lite",
            "Gemini 3.5 Flash Lite",
            ("minimal", "low", "medium", "high"),
        ),
        ModelCatalogEntry(
            "gemini:gemini-3.1-flash-lite",
            "Gemini 3.1 Flash Lite",
            ("low", "medium", "high"),
        ),
        ModelCatalogEntry(
            "gemini:gemini-3.6-flash",
            "Gemini 3.6 Flash",
            ("minimal", "low", "medium", "high"),
        ),
        ModelCatalogEntry(
            "gemini:gemini-3.5-flash",
            "Gemini 3.5 Flash",
            ("minimal", "low", "medium", "high"),
        ),
        ModelCatalogEntry(
            "gemini:gemini-3.1-pro-preview",
            "Gemini 3.1 Pro (Preview)",
            ("low", "medium", "high"),
        ),
    ],
    "deepseek": [
        # On the Responses API `reasoning.effort` is BOTH the thinking toggle and
        # the effort dial -- `none` disables thinking outright -- so `none` belongs
        # in the declared vocabulary. `_responses_effort` picks the lowest declared
        # effort for a non-reasoning agent, which is what turns thinking off.
        # DeepSeek maps a requested effort to an actual one as
        # low->low, medium->high, high->high, xhigh->high, max->max, so only these
        # four are distinct.
        ModelCatalogEntry(
            "deepseek:deepseek-flash",
            "DeepSeek V4.1 Flash",
            ("none", "low", "high", "max"),
        ),
        ModelCatalogEntry(
            "deepseek:deepseek-v4-pro",
            "DeepSeek V4 Pro",
            ("none", "low", "high", "max"),
        ),
    ],
}


# Built-in text models with public keys in Sub2API's
# backend/internal/domain/constants.go: DefaultAntigravityModelMapping.
_ANTIGRAVITY_DEFAULT_CATALOG_IDS = frozenset(
    {
        "gemini-4-carbon",
        "gemini-4-argon",
        "gemini-3.8-flash",
        "gemini-3.7-flash",
        "gemini-3.6-flash",
        "gemini-3.1-pro-preview",
    }
)


def model_catalog_for(provider: str, settings: Settings) -> list[ModelCatalogEntry]:
    entries = MODEL_CATALOG[provider]
    if provider != "gemini":
        return entries
    try:
        if effective_mode(provider, settings) != "subscription":
            return entries
        base_url = gemini_antigravity_base_url(
            subscription_base_url(provider, settings)
        )
    except RouteConfigError:
        return entries
    if not base_url:
        return entries

    ids = gemini_antigravity_model_ids(base_url, subscription_key(provider, settings))
    if ids is None:
        ids = _ANTIGRAVITY_DEFAULT_CATALOG_IDS
    return [
        replace(
            entry,
            reasoning_efforts=tuple(
                effort for effort in entry.reasoning_efforts if effort != "minimal"
            ),
        )
        for entry in entries
        if entry.id.removeprefix("gemini:") in ids
    ]


def catalog_entry(model_id: str) -> ModelCatalogEntry | None:
    """Return curated capabilities for a selectable model, if known."""
    return next(
        (
            entry
            for entries in MODEL_CATALOG.values()
            for entry in entries
            if entry.id == model_id
        ),
        None,
    )


OPENAI_WEB_SEARCH_TOOL = {"type": "web_search"}

# Claude ids name their family before the version (``claude-opus-4-8``,
# ``claude-sonnet-5``, ``claude-haiku-4-5-20251001``). Pre-4 ids used the
# opposite order (``claude-3-5-haiku-20241022``) and deliberately do not match,
# so they classify as legacy -- which is exactly right, since every capability
# gated on this parser arrived with the 4.6 generation.
_ANTHROPIC_VERSION = re.compile(
    r"^claude-(?:opus|sonnet|haiku|fable|mythos)-(\d+)(?:-(\d+))?"
)
# Adaptive thinking, `output_config.effort`, and the dynamic-filtering
# web-search tool all require this generation or newer.
_ANTHROPIC_MODERN = (4, 6)
# Thinking is always on for these families; an explicit disabled config is a 400.
_ANTHROPIC_ALWAYS_THINKING = ("claude-fable-", "claude-mythos-", "claude-opus-5-5")


def anthropic_version(model: str) -> tuple[int, int] | None:
    """Parse a bare Claude id into a comparable ``(major, minor)``, or ``None``.

    ``None`` means "older than the 4.x family, or not a recognizable Claude id" --
    treat it as supporting none of the 4.6+ request surface.
    """
    match = _ANTHROPIC_VERSION.match(model.casefold())
    if match is None:
        return None
    return int(match.group(1)), int(match.group(2) or 0)


def anthropic_web_search_tool(model_id: str) -> dict[str, Any]:
    """Pick the Anthropic web-search tool variant for a (possibly bare) Claude model id.

    ``web_search_20260209`` (dynamic filtering) requires Opus 4.6+ / Sonnet 4.6+;
    anything older -- Haiku 4.5, and any pre-4.6 id reachable through the custom
    model field -- must get the basic ``web_search_20250305`` or the Messages API
    rejects the tool definition with a 400 before any search runs.
    """
    _provider, model = split_provider(model_id)
    version = anthropic_version(model)
    modern = version is not None and version >= _ANTHROPIC_MODERN
    tool_type = "web_search_20260209" if modern else "web_search_20250305"
    return {"type": tool_type, "name": "web_search", "max_uses": 5}


SearchMode = Literal["auto", "native", "tool", "off"]
SearchStrategy = Literal[
    "none",
    "tool",
    "native_anthropic",
    "native_openai",
    "native_gemini",
    "native_deepseek",
]
_NATIVE_SEARCH_STRATEGIES: dict[str, SearchStrategy] = {
    "anthropic": "native_anthropic",
    "openai": "native_openai",
    "gemini": "native_gemini",
    "deepseek": "native_deepseek",
}


@dataclass(frozen=True)
class SearchPlan:
    provider: str
    strategy: SearchStrategy


def split_provider(model_id: str) -> tuple[str, str]:
    """Split ``"provider:model"`` into ``(provider, model)``.

    A bare id, or one whose prefix is not a known provider (e.g. a Workday-style
    ``"tenant:site"`` that is never a model id), defaults to Anthropic so legacy
    Claude ids pass through unchanged.
    """
    prefix, sep, rest = model_id.partition(":")
    if sep and prefix in PROVIDERS:
        return prefix, rest
    return "anthropic", model_id


def _provider_model_id(provider: str, name: str) -> str:
    if provider == "anthropic" and split_provider(name) == (provider, name):
        return name
    return f"{provider}:{name}"


def plan_search(model_id: str, mode: SearchMode) -> SearchPlan:
    """Choose a provider-native or tool-backed search strategy without I/O."""
    provider, _model = split_provider(model_id)
    if mode == "off":
        return SearchPlan(provider, "none")
    if mode == "tool":
        return SearchPlan(provider, "tool")

    native_strategy = (
        _NATIVE_SEARCH_STRATEGIES.get(provider)
        if supports_native_search(model_id)
        else None
    )
    if mode == "native" and native_strategy is None:
        raise ValueError(
            f"search_mode=native but model {model_id!r} has no native web search; use auto or tool"
        )
    return SearchPlan(provider, native_strategy or "tool")


@dataclass(frozen=True)
class ProviderCapabilities:
    """Provider-native features safe to request for a resolved model."""

    supports_reasoning: bool
    supports_native_citations: bool
    supports_prompt_cache: bool


_NO_PROVIDER_CAPABILITIES = ProviderCapabilities(False, False, False)

# Keep GenerateContent within a single hop, including on compatible gateways
# where long-decode continuation support can differ from Google's SDK.
_GEMINI_4_OUTPUT_LIMITS = {
    "gemini-4-argon": 32_768,
    "gemini-4-carbon": 32_768,
    "gemini-4-hydrogen": 65_536,
    "gemini-4-neon": 65_536,
}


def provider_capabilities(model_id: str) -> ProviderCapabilities:
    """Return conservative capabilities without importing a provider SDK."""
    if not model_id:
        return _NO_PROVIDER_CAPABILITIES
    prefix, separator, _rest = model_id.partition(":")
    if separator and prefix not in PROVIDERS:
        return _NO_PROVIDER_CAPABILITIES

    provider, model = split_provider(model_id)
    folded = model.casefold()
    if provider == "anthropic" and folded.startswith("claude-"):
        # Reasoning means `thinking={"type": "adaptive"}` + `output_config.effort`,
        # and BOTH arrived with the 4.6 generation: adaptive is rejected on 4.5 and
        # older (they need `{"type": "enabled", "budget_tokens": N}`), and `effort`
        # errors outright on Sonnet 4.5 / Haiku 4.5. agno cannot catch this for us --
        # its NON_THINKING_MODELS guard only covers the Haiku 3 and 3.5 families --
        # so a pre-4.6 id would reach the API and 400 at runtime.
        version = anthropic_version(model)
        reasoning = version is not None and version >= _ANTHROPIC_MODERN
        return ProviderCapabilities(reasoning, True, True)
    if provider == "openai" and folded.startswith(("gpt-", "o1", "o3", "o4")):
        return ProviderCapabilities(
            folded.startswith(("gpt-5", "o1", "o3", "o4"))
            or folded
            in {
                "gpt-6.2-astra",
                "gpt-6.2-sol",
                "gpt-6.1-terra",
                "gpt-6.1-sol",
                "gpt-6-astra",
                "gpt-6-sol",
                "gpt-6-luna",
            },
            True,
            True,
        )
    if provider == "gemini" and folded.startswith("gemini-"):
        return ProviderCapabilities(
            folded in _GEMINI_4_OUTPUT_LIMITS or folded.startswith(("gemini-3", "gemini-2.5")),
            True,
            True,
        )
    if provider == "deepseek" and folded.startswith("deepseek-"):
        # Standalone Search returns source URLs as function results rather than
        # Responses `url_citation` annotations.
        return ProviderCapabilities(
            folded == "deepseek-flash" or folded.startswith("deepseek-v4"), False, True
        )
    return _NO_PROVIDER_CAPABILITIES


def supports_native_search(model_id: str) -> bool:
    """Whether the provider has an integrated search API for this model.

    DeepSeek uses its standalone Search API with ordinary function calling,
    so Flash and Pro share the same search support.
    """
    provider, _model = split_provider(model_id)
    return bool(_NATIVE_SEARCH_STRATEGIES.get(provider))


def _settings_provider_key(settings: Settings, provider: str) -> str:
    spec = provider_spec(provider)
    return str(getattr(settings, spec.api_key_field, "") or "") if spec else ""


def resolve_api_key(model_id: str, *, settings: Settings | None = None) -> str:
    """Select the shared provider key first, then fall back to the user's key.

    The non-raising half of the spend seam. It shares one cached policy
    evaluation with the enforcing half, so "which key?" and "may I spend?" can
    no longer be answered from two independently derived views of the same five
    facts.
    """
    from resume_tailor_harness.tenancy.spend import SpendGate

    return SpendGate(settings=settings).select(model_id).api_key


def resolve_route(model_id: str, *, settings: Settings | None = None) -> "SpendDecision":
    """The full ``SpendDecision`` for ``model_id``: key *and* endpoint.

    ``resolve_api_key`` answers half the question. Once a provider can be
    routed to a subscription gateway, "which key?" and "which endpoint?" are
    one decision -- a gateway key sent to ``api.anthropic.com`` fails, and so
    does an ``sk-ant-`` key sent to the gateway. Both come from the same
    ``SpendGate`` evaluation so they cannot disagree.
    """
    from resume_tailor_harness.tenancy.spend import SpendGate

    return SpendGate(settings=settings).select(model_id)


def model_access_available(model_id: str, *, settings: Settings | None = None) -> bool:
    """Whether the active user can fund a call to ``model_id`` right now."""

    # SpendGate is the single authority for direct and subscription funding.
    # Re-reading route mode or provider key maps here would create a second
    # policy evaluator that can disagree with the call-time decision.
    from resume_tailor_harness.tenancy.spend import SpendGate

    return SpendGate(settings=settings).available(model_id)


def provider_access_available(
    provider: str, *, settings: Settings | None = None
) -> bool:
    """Whether any catalogued model for ``provider`` is currently usable."""

    return any(
        model_access_available(entry.id, settings=settings)
        for entry in MODEL_CATALOG.get(provider, ())
    )


def _current_endpoint(model: Any, provider: str) -> str | None:
    """The base URL ``model`` is currently pointed at, in that SDK's spelling.

    Mirrors ``_endpoint_kwargs``: the three providers store it in three places,
    so reading it back needs the same three-way split.
    """
    if provider in {"openai", "deepseek"}:
        value = getattr(model, "base_url", None)
        return str(value) if value else None
    params = getattr(model, "client_params", None) or {}
    if provider == "anthropic":
        return params.get("base_url")
    if provider == "gemini":
        return (params.get("http_options") or {}).get("base_url")
    return None


def _endpoint_target(model: Any, provider: str, sdk_base_url: str | None) -> str | None:
    """Resolve an SDK endpoint, restoring the adapter default when unset.

    ``base_url=None`` means "use the provider default", which is not the same
    as "no base URL": the DeepSeek class carries ``api.deepseek.com`` as a field
    default, so clearing it to ``None`` would break the direct path rather than
    restore it. Resolving that here -- rather than inside ``_apply_endpoint``
    alone -- is what lets the caller compare current against target without
    the unrouted DeepSeek case reporting a change on every single refresh.
    """
    if provider in {"openai", "deepseek"}:
        return sdk_base_url or type(model).__dataclass_fields__["base_url"].default
    return sdk_base_url


def _apply_endpoint(model: Any, provider: str, base_url: str | None) -> None:
    """Repoint an already-built model, including back to its own default."""
    if provider in {"openai", "deepseek"}:
        model.base_url = base_url
        return
    params = dict(getattr(model, "client_params", None) or {})
    if provider == "anthropic":
        params.pop("base_url", None)
        params.update(_endpoint_kwargs(provider, base_url).get("client_params", {}))
    elif provider == "gemini":
        _apply_gemini_endpoint(params, base_url)
    model.client_params = params or None


def refresh_agent_api_key(agent: object, *, settings: Settings | None = None) -> None:
    """Refresh a reusable agent when its shared allowance changes key source.

    Also re-points it when routing changes. Key and endpoint move together --
    a gateway key left aimed at ``api.anthropic.com`` authenticates nothing --
    so refreshing one without the other is worse than refreshing neither.
    """

    from resume_tailor_harness.tenancy.context import current_context
    from resume_tailor_harness.tenancy.costs import normalize_provider

    context = current_context()
    model = getattr(agent, "model", None)
    if context is None or model is None:
        return
    provider_value = getattr(model, "provider", None)
    get_provider = getattr(model, "get_provider", None)
    if not provider_value and callable(get_provider):
        provider_value = get_provider()
    provider = normalize_provider(str(provider_value or ""))
    model_name = str(getattr(model, "id", "") or "")
    if not provider or not model_name:
        return
    model_id = _provider_model_id(provider, model_name)
    route = resolve_route(model_id, settings=settings)
    selected = route.api_key or None
    target_base_url = _endpoint_target(model, provider, route.sdk_base_url)
    context.selected_model_own_keys[id(model)] = route.own_key
    if getattr(model, "api_key", None) == selected and _current_endpoint(
        model, provider
    ) == target_base_url:
        return
    model.api_key = selected
    _apply_endpoint(model, provider, target_base_url)
    # Agno caches clients after first use. Clearing them makes the next request
    # honor the newly selected credential and endpoint instead of retaining the
    # old client.
    if hasattr(model, "client"):
        model.client = None
    if hasattr(model, "async_client"):
        model.async_client = None


def missing_model_keys(settings: Settings) -> list[str]:
    """Configured mid/cheap tier models whose provider key is absent.

    Returns ``"tier (model)"`` labels for surfaces that gate LLM features on
    key presence (coach router, interview router, coach CLI).
    """
    configured = (("mid", settings.mid_model), ("cheap", settings.cheap_model))
    return [
        f"{tier} ({model})"
        for tier, model in configured
        if not resolve_api_key(model, settings=settings)
    ]


_ANTHROPIC_MAX_OPTIONAL_PROPERTIES = 24
_ANTHROPIC_MAX_UNION_PROPERTIES = 16


def _pydantic_json_schema(output_schema: Any) -> dict[str, Any] | None:
    """Return a detached JSON schema for a Pydantic output model, when possible."""
    if isinstance(output_schema, dict):
        return deepcopy(output_schema)
    if isinstance(output_schema, type) and issubclass(output_schema, BaseModel):
        return output_schema.model_json_schema()
    return None


def _walk_json_schema(value: Any):
    """Yield every mapping node in a JSON-compatible schema."""
    if isinstance(value, dict):
        yield value
        for child in value.values():
            yield from _walk_json_schema(child)
    elif isinstance(value, list):
        for child in value:
            yield from _walk_json_schema(child)


def _openai_schema_has_dynamic_keys(output_schema: Any) -> bool:
    """Whether an output needs dictionary keys OpenAI strict mode cannot express.

    Strict objects require a closed set of properties. Agno preserves typed
    dictionaries but omits them from ``required``, so they fail at the request
    boundary; closing those dictionaries instead would silently erase their
    contents. Inspect the original schema, before Agno closes untyped maps.
    Named models may allow extras for storage compatibility without needing
    dynamic keys in generated output, so that alone does not trigger fallback.
    """
    schema = _pydantic_json_schema(output_schema)
    if schema is None:
        return False
    return any(
        isinstance(node.get("additionalProperties"), dict)
        or (
            node.get("type") == "object"
            and not node.get("properties")
            and node.get("additionalProperties") is not False
        )
        for node in _walk_json_schema(schema)
    )


def _anthropic_schema_exceeds_limits(output_schema: Any) -> bool:
    """Whether Claude's native grammar compiler will reject ``output_schema``."""
    schema = _pydantic_json_schema(output_schema)
    if schema is None:
        return False

    optional_properties = 0
    union_properties = 0
    for node in _walk_json_schema(schema):
        properties = node.get("properties")
        if isinstance(properties, dict):
            required = set(node.get("required", ()))
            optional_properties += len(set(properties) - required)
        if any(
            isinstance(node.get(keyword), list) and len(node[keyword]) > 1
            for keyword in ("anyOf", "oneOf")
        ):
            union_properties += 1
        schema_types = node.get("type")
        if isinstance(schema_types, list) and len(schema_types) > 1:
            union_properties += 1

    return (
        optional_properties > _ANTHROPIC_MAX_OPTIONAL_PROPERTIES
        or union_properties > _ANTHROPIC_MAX_UNION_PROPERTIES
    )


def _without_ref_siblings(schema: dict[str, Any]) -> dict[str, Any]:
    """Remove JSON Schema keywords providers reject beside ``$ref``."""
    normalized = deepcopy(schema)
    for node in _walk_json_schema(normalized):
        if "$ref" not in node:
            continue
        for key in tuple(node):
            if key != "$ref" and not key.startswith("$"):
                del node[key]
    return normalized


def _without_openai_regex_lookaround(schema: dict[str, Any]) -> dict[str, Any]:
    """Drop regex assertions unsupported by OpenAI's schema compiler.

    Pydantic emits a negative-lookahead pattern for every ``Decimal`` string
    branch. OpenAI rejects that request before generation; omitting only the
    unsupported pattern keeps the accepted JSON types intact, while Pydantic
    still performs the full local validation after generation.
    """
    normalized = deepcopy(schema)
    lookaround_tokens = ("(?=", "(?!", "(?<=", "(?<!")
    for node in _walk_json_schema(normalized):
        pattern = node.get("pattern")
        if isinstance(pattern, str) and any(
            token in pattern for token in lookaround_tokens
        ):
            del node["pattern"]
    return normalized


@lru_cache(maxsize=1)
def _compatible_openai_responses_class():
    from agno.models.openai.responses import OpenAIResponses

    class CompatibleOpenAIResponses(StreamLifecycle, OpenAIResponses):
        """Emit legal reference nodes, omit empty reasoning, keep truncation."""

        def _format_messages(self, messages, compress_tool_results=False, tools=None):
            from agno.utils.message import (
                normalize_tool_messages,
                reformat_tool_call_ids,
            )

            messages = reformat_tool_call_ids(
                normalize_tool_messages(messages), provider="openai_responses"
            )
            formatted = super()._format_messages(messages, compress_tool_results, tools)
            if self._chains_responses():
                return formatted
            # Stateless tool continuations must retain server search results.
            # Keep their opaque provider payload out of the browser event stream.
            for message in messages:
                searches = (message.provider_data or {}).get("native_search_items", [])
                if not searches or message.role != "assistant":
                    continue
                call_ids = {
                    call.get("call_id", call.get("id"))
                    for call in message.tool_calls or []
                }
                for index, row in enumerate(formatted):
                    if not isinstance(row, dict):
                        continue
                    owns_call = (
                        row.get("type") == "function_call"
                        and row.get("call_id") in call_ids
                    )
                    owns_text = (
                        not call_ids
                        and row.get("role") == "assistant"
                        and row.get("content") == message.content
                    )
                    if owns_call or owns_text:
                        formatted[index:index] = searches
                        break
            return formatted

        def _parse_provider_response_delta(
            self, stream_event, assistant_message, tool_use
        ):
            return responses_delta(
                self,
                stream_event,
                assistant_message,
                tool_use,
                super()._parse_provider_response_delta,
            )

        def _parse_provider_response(self, response, **kwargs):
            """Preserve "this response stopped early" past agno's parser.

            agno reads ``status == "incomplete"``, logs it under a misleading
            "Background response ..." headline (the check sits outside the
            background branch, so it fires for every non-streaming call), and
            then drops it: ``_parse_provider_response`` gets the whole
            ``Response`` but copies neither the status nor
            ``incomplete_details`` onto ``ModelResponse``. The truncated body
            then flows into three JSON parsers, fails all of them, and reaches
            ``expect_schema`` as a bare ``str`` -- indistinguishable from a
            refusal or a rejected schema, which is the difference between
            "raise the output budget" and "fix the prompt".

            Recorded rather than raised: agno's ``invoke`` rewraps any
            exception as ``ModelProviderError``, which would lose the type
            anyway *and* escape call sites that deliberately degrade on
            ``UnparsedAgentOutput``.
            """
            parsed = super()._parse_provider_response(response, **kwargs)
            searches = [
                item.model_dump(exclude_none=True)
                for item in response.output or []
                if item.type == "web_search_call"
            ]
            if searches:
                parsed.provider_data = dict(parsed.provider_data or {})
                parsed.provider_data["native_search_items"] = searches
            if getattr(response, "status", None) != "incomplete":
                return parsed
            details = getattr(response, "incomplete_details", None)
            if parsed.provider_data is None:
                parsed.provider_data = {}
            parsed.provider_data[INCOMPLETE_KEY] = {
                "reason": getattr(details, "reason", None) or str(details or "unknown"),
                "ceiling": self.max_output_tokens,
            }
            return parsed

        def get_request_params(
            self,
            messages=None,
            response_format=None,
            tools=None,
            tool_choice=None,
            run_response=None,
        ):
            params = super().get_request_params(
                messages=messages,
                response_format=response_format,
                tools=tools,
                tool_choice=tool_choice,
                run_response=run_response,
            )
            text_format = params.get("text", {}).get("format", {})
            schema = text_format.get("schema")
            if isinstance(schema, dict):
                schema = _without_ref_siblings(schema)
                if self.provider == "OpenAI":
                    schema = _without_openai_regex_lookaround(schema)
                text_format["schema"] = schema
            if not params.get("reasoning"):
                params.pop("reasoning", None)
            return params

    return CompatibleOpenAIResponses


@lru_cache(maxsize=1)
def _compatible_deepseek_responses_class():
    """DeepSeek on the Responses API, with agno's reasoning defects corrected.

    Subclasses the OpenAI Responses adapter because DeepSeek serves the same
    wire format at its own ``base_url`` -- which also inherits the truncation
    recording and ``$ref``-sibling stripping that class already does.
    """
    OpenAIResponses = _compatible_openai_responses_class()

    @dataclass
    class CompatibleDeepSeekResponses(OpenAIResponses):  # type: ignore[valid-type,misc]
        id: str = "deepseek-flash"
        name: str = "DeepSeek"
        # Load-bearing, not cosmetic: `tenancy.costs.normalize_provider` tests
        # for "openai" BEFORE "deepseek", so inheriting the parent's "OpenAI"
        # would bill every DeepSeek call against the OpenAI budget, select the
        # OpenAI key, and mislabel `_agent_model_id` as `openai:deepseek-...`.
        provider: str = "DeepSeek"
        base_url: str | httpx.URL | None = "https://api.deepseek.com"
        # DeepSeek's `strict` gates VALIDATION OF THE REQUEST SCHEMA, not
        # constrained decoding of the response -- unlike OpenAI, where a strict
        # schema is compiled into a grammar that makes a stray key or a
        # wrong-typed field impossible to emit. Measured against instructions
        # that deliberately violate the schema: strict=True still returned a
        # wrong-typed field 6/6 and leaked an undeclared key 5/6, versus 6/6 and
        # 6/6 for strict=False. It enforces nothing.
        #
        # What it does do is reject a bare `anyOf` -- the shape pydantic emits
        # for EVERY Optional field -- with `400 Invalid json schema: field
        # `anyOf`: missing field `type``. Satisfying that needs a sibling
        # `type`, which must be a single scalar (a list is rejected, and so is
        # `object`), so a nullable OBJECT field can only be annotated `null`.
        # Measured across `FitScore` and `JobCriteriaExtract` at n=10 per arm,
        # strict=True + that annotation was indistinguishable from strict=False
        # on the raw schema: 10/10 valid and 10/10 populated on every
        # nullable-object field either way. So the rewrite bought nothing, and
        # the one future in which it starts mattering is the bad one -- if
        # DeepSeek ever implements real constrained decoding, `type: "null"`
        # becomes a real constraint and silently nulls those fields.
        #
        # Sending the same unmodified schema OpenAI gets is therefore both
        # simpler and safer. `expect_schema` + pydantic remain the real gate,
        # which is where enforcement actually lives for this provider.
        strict_output: bool = False

        def _parse_provider_response(self, response, **kwargs):
            """Hand back DeepSeek's real chain-of-thought, not an echo of the answer.

            agno looks for reasoning in a reasoning item's ``summary``. DeepSeek
            documents that ``reasoning.summary`` is "accepted but no summary is
            generated", and live responses confirm it: ``summary`` is always
            ``[]`` while the actual reasoning sits in
            ``content[].text`` under ``type == "reasoning_text"``. Finding no
            summary, agno falls through to ``reasoning_content =
            response.output_text`` -- copying the visible answer into the
            reasoning channel on **every** non-streaming call. Sending
            ``reasoning_summary="auto"`` does not prevent this; that only guards
            the streaming branch.
            """
            parsed = super()._parse_provider_response(response, **kwargs)
            texts: list[str] = []
            for item in getattr(response, "output", None) or []:
                if getattr(item, "type", None) != "reasoning":
                    continue
                for part in getattr(item, "content", None) or []:
                    text = (
                        part.get("text")
                        if isinstance(part, dict)
                        else getattr(part, "text", None)
                    )
                    if isinstance(text, str) and text:
                        texts.append(text)
            content = getattr(parsed, "content", None)
            reasoning = getattr(parsed, "reasoning_content", None)
            if texts:
                parsed.reasoning_content = "".join(texts)
            elif isinstance(reasoning, str) and reasoning == content:
                # No reasoning item at all (effort="none"): whatever agno put
                # here is the echo. The visible answer is never reasoning.
                parsed.reasoning_content = None
            return parsed

        def _parse_provider_response_delta(
            self, stream_event, assistant_message, tool_use
        ):
            """Map DeepSeek's streamed reasoning, which agno has no branch for.

            DeepSeek streams chain-of-thought as ``response.reasoning_text.delta``
            (measured: 177 deltas on one ``effort="max"`` turn). agno handles only
            ``response.reasoning_summary_text.delta``, so every one of those was
            dropped and a reasoning turn streamed no reasoning at all.
            """
            if getattr(stream_event, "type", None) == "response.reasoning_text.delta":
                from agno.models.response import ModelResponse

                delta = getattr(stream_event, "delta", None)
                model_response = ModelResponse()
                if isinstance(delta, str) and delta:
                    model_response.reasoning_content = delta
                return model_response, tool_use
            return super()._parse_provider_response_delta(
                stream_event, assistant_message, tool_use
            )

    return CompatibleDeepSeekResponses


@lru_cache(maxsize=1)
def _compatible_gemini_class():
    from agno.models.google import Gemini

    class CompatibleGemini(StreamLifecycle, Gemini):
        """Gemini adapter that preserves dictionaries and referenced item types."""

        def get_client(self):
            if not gemini_antigravity_base_url(_current_endpoint(self, "gemini")):
                return super().get_client()
            if self.client is None:
                from google import genai

                # Agno consults the Vertex environment before choosing which
                # credential to pass. This gateway always takes the route key.
                if not self.api_key:
                    raise ValueError(
                        "No Gemini subscription key is available for Antigravity."
                    )
                self.client = genai.Client(
                    api_key=self.api_key,
                    vertexai=False,
                    http_options=(self.client_params or {}).get("http_options"),
                )
            return self.client

        def _get_metrics(self, response_usage):
            metrics = super()._get_metrics(response_usage)
            # Generate Content reports candidates and thoughts separately.
            # Agno 3.1.3 only puts candidates in output_tokens; normalize at
            # the provider boundary so downstream billing counts both once.
            metrics.output_tokens = (response_usage.candidates_token_count or 0) + (
                response_usage.thoughts_token_count or 0
            )
            metrics.input_tokens = (response_usage.prompt_token_count or 0) + (
                response_usage.tool_use_prompt_token_count or 0
            )
            metrics.total_tokens = metrics.input_tokens + metrics.output_tokens
            return metrics

        def _parse_provider_response_delta(self, response_delta, **kwargs):
            parsed = gemini_delta(
                response_delta,
                super()._parse_provider_response_delta(response_delta, **kwargs),
            )
            return self._keep_parts(response_delta, parsed)

        def _parse_provider_response(self, response, **kwargs):
            return self._keep_parts(
                response, super()._parse_provider_response(response, **kwargs)
            )

        @staticmethod
        def _keep_parts(response, parsed):
            candidates = getattr(response, "candidates", None) or []
            parts = (
                getattr(getattr(candidates[0], "content", None), "parts", None)
                if candidates
                else None
            )
            if parts:
                parsed.provider_data = dict(parsed.provider_data or {})
                parsed.provider_data["gemini_content_parts"] = [
                    part.model_dump_json(exclude_none=True) for part in parts
                ]
            return parsed

        def _format_messages(self, messages, compress_tool_results=False):
            from google.genai.types import Content, Part
            from agno.utils.message import normalize_tool_messages

            formatted = []
            system = None
            for message in normalize_tool_messages(messages):
                saved = (message.provider_data or {}).get("gemini_content_parts")
                if message.role == "assistant" and saved:
                    rows = [
                        Content(
                            role="model",
                            parts=[Part.model_validate_json(part) for part in saved],
                        )
                    ]
                else:
                    rows, instruction = super()._format_messages(
                        [message], compress_tool_results
                    )
                    if instruction is not None:
                        system = instruction
                    if message.role == "tool" and message.tool_call_id:
                        for row in rows:
                            for part in row.parts or []:
                                if part.function_response is not None:
                                    part.function_response.id = message.tool_call_id
                for row in rows:
                    if formatted and formatted[-1].role == row.role:
                        formatted[-1].parts.extend(row.parts or [])
                    else:
                        formatted.append(row)
            return formatted, system

        def get_request_params(
            self,
            system_message=None,
            response_format=None,
            tools=None,
            tool_choice=None,
        ):
            structured = isinstance(response_format, type) and issubclass(
                response_format, BaseModel
            )
            params = super().get_request_params(
                system_message=system_message,
                response_format=None if structured else response_format,
                tools=tools,
                tool_choice=tool_choice,
            )
            config = params.get("config")
            if config is None:
                from google.genai.types import GenerateContentConfig

                config = GenerateContentConfig()
                params["config"] = config
            if config.thinking_config is not None and gemini_antigravity_base_url(
                _current_endpoint(self, "gemini")
            ):
                from google.genai.types import HttpOptions

                # The SDK dumps nested thinking fields in snake_case. Sub2API
                # reads camelCase and treats an unrecognized level as high.
                thinking = {
                    to_camel(field): setting
                    for field, setting in config.thinking_config.model_dump(
                        mode="json", exclude_none=True
                    ).items()
                }
                if thinking.get("thinkingLevel") == "MINIMAL":
                    thinking["thinkingLevel"] = "LOW"
                config.thinking_config = None
                http_options = config.http_options or HttpOptions()
                extra_body = dict(http_options.extra_body or {})
                generation = dict(extra_body.get("generationConfig", {}))
                generation["thinkingConfig"] = thinking
                extra_body["generationConfig"] = generation
                config.http_options = http_options.model_copy(
                    update={"extra_body": extra_body}
                )
            if self.search and tools:
                from agno.utils.gemini import format_function_definitions
                from google.genai.types import ToolConfig

                if not self.id.startswith(("gemini-3", "gemini-4")):
                    raise ValueError(
                        "This Gemini model cannot combine native search with function tools; select tool search mode."
                    )
                function_tool = format_function_definitions(tools)
                config.tools = [*(config.tools or [])]
                if function_tool is not None:
                    config.tools.append(function_tool)
                config.tool_config = config.tool_config or ToolConfig()
                config.tool_config.include_server_side_tool_invocations = True
            if isinstance(response_format, type) and issubclass(
                response_format, BaseModel
            ):
                config.response_mime_type = "application/json"
                config.response_schema = None
                config.response_json_schema = _without_ref_siblings(
                    response_format.model_json_schema()
                )
            return params

    return CompatibleGemini


@lru_cache(maxsize=1)
def _compatible_claude_class():
    from agno.models.anthropic import Claude

    class CompatibleClaude(StreamLifecycle, Claude):
        def _parse_provider_response_delta(
            self, response, response_format=None, **kwargs
        ):
            return anthropic_delta(
                response,
                super()._parse_provider_response_delta(
                    response, response_format=response_format, **kwargs
                ),
            )

    return CompatibleClaude


def use_json_mode_for(model: Any, output_schema: Any = None) -> bool:
    """Whether an ``output_schema`` agent over ``model`` must use JSON mode.

    Providers without native/json_schema structured outputs
    honour an ``output_schema`` only via ``response_format`` JSON mode; without
    it they intermittently return prose that agno cannot parse, falling back to
    the raw ``str``. Providers with native support keep their stricter
    structured outputs unless a Claude schema exceeds Anthropic's grammar
    limits or an OpenAI schema needs dynamic dictionary keys. These schemas
    use JSON mode plus local Pydantic validation instead of failing the request
    with HTTP 400 or losing dictionary contents to a closed object schema.
    """
    if not getattr(model, "supports_native_structured_outputs", False):
        return True
    if getattr(model, "provider", None) == "OpenAI":
        return _openai_schema_has_dynamic_keys(output_schema)
    return getattr(
        model, "provider", None
    ) == "Anthropic" and _anthropic_schema_exceeds_limits(output_schema)


def _anthropic_thinking(
    model: str, *, reasoning: bool
) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """Return the ``(thinking, output_config)`` pair for a bare Claude id.

    Anthropic has the same hazard as Gemini -- an unset thinking config is
    "provider decides", not "off" -- but the default differs by generation:
    omitting ``thinking`` runs ADAPTIVE on Sonnet 5/5.5 and Opus 5, and runs
    without thinking on Opus 4.8/4.7 and everything older. Leaving the config
    unset on a Sonnet 5 tier silently bought thinking on every non-reasoning
    agent -- and because
    thinking shares the ``max_tokens`` budget with the response text, that
    truncated large structured outputs into the unparsed-``str`` failure
    ``expect_schema`` exists to diagnose. So bound it explicitly.
    """
    if reasoning:
        return {"type": "adaptive"}, {"effort": "high"}
    folded = model.casefold()
    if folded.startswith("claude-sonnet-5-5"):
        # Sonnet 5.5 rejects `disabled`. `between_tools` removes up-front
        # thinking; low effort bounds the thinking still possible between tools.
        return {"type": "between_tools"}, {"effort": "low"}
    if folded.startswith(_ANTHROPIC_ALWAYS_THINKING):
        # Opus 5.5, Fable, and Mythos reject disabled thinking.
        return None, None
    version = anthropic_version(model)
    if version is None or version < _ANTHROPIC_MODERN:
        # Pre-4.6 ids: omitting the config already means no thinking on that
        # generation, so there is nothing to bound -- and agno rejects a thinking
        # config on the Haiku 3/3.5 families outright.
        return None, None
    # Accepted on Sonnet 5, Opus 4.8/4.7/4.6, Sonnet 4.6, and Haiku 5.5.
    # Opus 5 and Haiku 5.5 require high or below when disabled. No effort
    # override is sent here, so their defaults (high / medium) are valid.
    return {"type": "disabled"}, None


def _anthropic_max_tokens(model: str, *, reasoning: bool) -> int:
    """Bound Claude's output budget instead of inheriting agno's 8192 default.

    ``max_tokens`` caps thinking PLUS response text, so 8192 is shared between a
    reasoning budget and the full JSON body -- enough to truncate a
    ``ResumeContent`` or starve a scout's web-search tool loop, both of which
    surface as an unparsed ``str`` rather than an HTTP error. These calls are
    non-streaming, so stay near the SDK's ~16000 non-streaming guidance rather
    than the models' 128K ceiling, and honor the per-model non-streaming ceiling
    the SDK enforces (Opus 4/4.1 only) so a custom id cannot raise ValueError.
    """
    want = 32000 if reasoning else 16000
    if anthropic_version(model) is None:
        # Pre-4 and unrecognized custom IDs may have much smaller model output
        # limits than the SDK's non-streaming guidance. Keep a conservative cap.
        want = min(want, 4096)
    try:
        from anthropic._constants import MODEL_NONSTREAMING_TOKENS
    except ImportError:  # pragma: no cover - private SDK constant
        return want
    ceiling = MODEL_NONSTREAMING_TOKENS.get(model)
    return min(want, ceiling) if ceiling else want


def _configured_model_option(model_id: str, suffix: str) -> str | None:
    """Resolve per-tier tuning for ``model_id`` from effective settings."""
    settings = get_settings()
    for tier in ("premium", "mid", "cheap"):
        if getattr(settings, f"{tier}_model", None) == model_id:
            value = getattr(settings, f"{tier}_{suffix}", None)
            if value:
                return str(value)
    return None


def _reasoning_effort_for(model_id: str, provider: str) -> str:
    configured = _configured_model_option(model_id, "reasoning_effort")
    entry = catalog_entry(model_id)
    if configured and entry and configured in entry.reasoning_efforts:
        return configured
    if provider == "anthropic" and split_provider(model_id)[1] == "claude-haiku-5-5":
        return "medium"
    return "max" if provider == "deepseek" else "high"


_EFFORT_ORDER = ("none", "minimal", "low", "medium", "high", "xhigh", "max")
_DEEPSEEK_FLASH_LEGACY_IDS = {
    "deepseek:deepseek-v4-flash",
    "deepseek:deepseek-v4-flash-vision-exp",
}


def _responses_effort(model_id: str, provider: str, *, reasoning: bool) -> str | None:
    """Resolve the explicit ``reasoning.effort`` for a catalogued Responses model.

    Shared by OpenAI and DeepSeek because both speak the Responses API. For
    DeepSeek this single value is also the thinking **toggle**: its lowest
    declared effort is ``none``, which is how a non-reasoning agent turns
    thinking off. The retired Flash IDs share the current Flash vocabulary.
    Other uncatalogued IDs return ``None`` because their vocabulary is unknown.
    """
    entry = catalog_entry(model_id)
    if (
        entry is None
        and provider == "deepseek"
        and model_id in _DEEPSEEK_FLASH_LEGACY_IDS
    ):
        # These retired IDs still route to V4.1 Flash. Preserve its explicit
        # thinking toggle without putting the old IDs back in the UI catalog.
        entry = catalog_entry("deepseek:deepseek-flash")
    if entry is None or not entry.reasoning_efforts:
        return None
    if not reasoning:
        return min(entry.reasoning_efforts, key=_EFFORT_ORDER.index)

    selected = _reasoning_effort_for(model_id, provider)
    if selected in entry.reasoning_efforts:
        return selected
    target = _EFFORT_ORDER.index(selected)
    return min(
        entry.reasoning_efforts,
        key=lambda effort: (
            abs(_EFFORT_ORDER.index(effort) - target),
            _EFFORT_ORDER.index(effort),
        ),
    )


def _openai_max_output_tokens(*, reasoning: bool) -> int:
    """Leave room for visible output after Responses API reasoning tokens.

    Deliberately not ``_anthropic_max_tokens``' number. That one sits near
    16000 because the Anthropic SDK enforces a per-model non-streaming ceiling
    (``MODEL_NONSTREAMING_TOKENS``) and raises above it -- a real constraint.
    The Responses API has no equivalent, and copying the figure across rationed
    output the model was willing to produce: a large structured response
    stopped at ``incomplete_details.reason="max_output_tokens"`` mid-string,
    and a body truncated that way parses as nothing, so the whole call was paid
    for and yielded zero. Being stingy here is a false economy; the ceiling's
    job is to bound a runaway, not to budget legitimate output.

    The reasoning figure is the larger one because on OpenAI -- unlike
    Anthropic, where ``thinking`` has its own budget -- reasoning tokens are
    spent out of this same allowance, so the same visible answer needs more.
    """
    return 64000 if reasoning else 32000


def _gemini_api_version_options(*, agno: bool = False) -> dict[str, str]:
    """Preserve Developer API defaults without overriding SDK configuration."""
    if os.getenv("GOOGLE_GENAI_API_VERSION"):
        return {}
    # Agno explicitly enables Vertex for "true"; otherwise SDK 3 resolves
    # ENTERPRISE before VERTEXAI, accepting both "true" and "1".
    vertex = os.getenv("GOOGLE_GENAI_USE_VERTEXAI", "")
    enterprise = os.getenv("GOOGLE_GENAI_USE_ENTERPRISE")
    if (agno and vertex.lower() == "true") or (
        (enterprise if enterprise is not None else vertex).lower() in {"true", "1"}
    ):
        return {}
    return {"api_version": "v1beta"}


def _apply_gemini_endpoint(params: dict[str, Any], base_url: str | None) -> None:
    http_options = dict(params.get("http_options") or {})
    previous = http_options.pop("base_url", None)
    if base_url:
        http_options["base_url"] = base_url
    if gemini_antigravity_base_url(base_url):
        http_options["api_version"] = "v1beta"
    elif gemini_antigravity_base_url(previous):
        http_options.pop("api_version", None)
        http_options.update(_gemini_api_version_options(agno=True))
    if http_options:
        params["http_options"] = http_options
    else:
        params.pop("http_options", None)


def _endpoint_kwargs(provider: str, base_url: str | None) -> dict[str, Any]:
    """Spell "send this elsewhere" the way ``provider``'s agno class wants.

    The three spellings are not interchangeable, and only one is a real field.
    Measured against the installed agno:

    * ``OpenAIResponses`` (and the DeepSeek subclass) declare ``base_url``.
    * ``Claude`` does **not**. It merges ``client_params`` into
      ``anthropic.Anthropic(**params)``, which is where ``base_url`` is
      accepted.
    * ``Gemini`` does not either, and google-genai takes an endpoint override
      only as ``http_options={"base_url": ...}``.

    Isolated here so ``build_model`` reads as one uniform decision. Note the
    Gemini branch supplies ``http_options`` via ``client_params``, overriding
    Agno's generated HTTP options. Callers needing a timeout must merge it into
    that dict alongside the route, as the Argon builder does.
    """
    if not base_url:
        return {}
    if provider in {"openai", "deepseek"}:
        return {"base_url": base_url}
    if provider == "anthropic":
        return {"client_params": {"base_url": base_url}}
    if provider == "gemini":
        params: dict[str, Any] = {}
        _apply_gemini_endpoint(params, base_url)
        return {"client_params": params}
    return {}


def _build_openai_responses(
    model_id: str, *, api_key: str | None, reasoning: bool, base_url: str | None = None
) -> Any:
    """Build an OpenAI model with the shared Responses request policy."""
    OpenAIResponses = _compatible_openai_responses_class()
    effort = _responses_effort(model_id, "openai", reasoning=reasoning)
    return OpenAIResponses(
        id=split_provider(model_id)[1],
        api_key=api_key,
        **_endpoint_kwargs("openai", base_url),
        # Agno's reasoning_effort Literal omits valid Responses values.
        reasoning={"effort": effort} if effort is not None else None,
        # Ask for a summary whenever a reasoning config is sent, including at
        # effort "none". Agno's Responses adapter treats "reasoning requested
        # but no summary requested" as "the visible output text *is* the
        # reasoning" and copies every output_text delta into reasoning_content.
        # Because a catalogued id always carries an explicit effort, that fired
        # on every OpenAI agent: the reply was duplicated into the reasoning
        # channel token by token, alternating the two event kinds on each delta
        # so the chat rendered one disclosure and one markdown block per token.
        # Verified live on gpt-5.6-terra -- accepted at every effort, drops the
        # duplication to zero, and a real reasoning call streams genuine
        # summaries (752 reasoning tokens) instead of an echo of its answer.
        # An uncatalogued id sends no reasoning config, so it asks for nothing.
        reasoning_summary="auto" if effort is not None else None,
        max_output_tokens=_openai_max_output_tokens(reasoning=reasoning),
        # AgentRunner owns retries so every attempt re-enters shared admission.
        max_retries=0,
        # Agno requests encrypted reasoning for stateless tool-call replay.
        store=False,
    )


def _build_deepseek_responses(
    model_id: str, *, api_key: str | None, reasoning: bool, base_url: str | None = None
) -> Any:
    """Build a DeepSeek model on the Responses API.

    DeepSeek is the fourth provider with the "unset means provider decides"
    trap, and on Responses the fix is a first-class parameter rather than the
    ``extra_body={"thinking": {"type": "disabled"}}`` side-channel the Chat
    Completions adapter needed: ``reasoning.effort`` is *both* the toggle and
    the dial, and ``none`` disables thinking. Verified live -- omitting
    ``reasoning`` entirely spent 46 reasoning tokens, ``effort="none"`` spends
    zero and emits no reasoning output item at all.
    """
    DeepSeekResponses = _compatible_deepseek_responses_class()
    effort = _responses_effort(model_id, "deepseek", reasoning=reasoning)
    return DeepSeekResponses(
        id=split_provider(model_id)[1],
        api_key=api_key,
        # Omitted when not routed, so the class default (api.deepseek.com)
        # stands -- passing base_url=None explicitly would null it instead.
        **_endpoint_kwargs("deepseek", base_url),
        reasoning={"effort": effort} if effort is not None else None,
        # Same rule as OpenAI: whenever a reasoning config is sent, ask for a
        # summary, or agno's streaming branch relabels every visible output_text
        # delta as reasoning. DeepSeek accepts the field and never generates a
        # summary (verified: `summary` is always `[]`), which is exactly why the
        # non-streaming echo needs its own override in the model class.
        reasoning_summary="auto" if effort is not None else None,
        max_output_tokens=_openai_max_output_tokens(reasoning=reasoning),
        max_retries=0,
        # Documented as unsupported and always reported back as false. Sent
        # anyway so the value we ask for matches the value we get.
        store=False,
    )


def prompt_cache_for(model_id: str, *, settings: Settings | None = None) -> bool:
    """Whether this agent should ask its provider to cache its system block.

    The one switch (``Settings.prompt_cache_enabled``) crossed with what the
    provider can actually do. Every agent that runs N times per run should pass
    this to ``build_model``: the instruction block is identical across those N
    calls, so paying full price for it N times is pure waste.

    Note this caches the *system* block, not turn messages — see the
    ``cache_system_prompt`` note in the root CLAUDE.md. Per-job context in a
    user message is not covered, which is why a run-constant document belongs
    in the system block rather than in the per-call prompt.
    """
    if not (settings or get_settings()).prompt_cache_enabled:
        return False
    return provider_capabilities(model_id).supports_prompt_cache


def build_model(
    model_id: str,
    api_key: str | None = None,
    *,
    cache_system_prompt: bool = False,
    reasoning: bool = False,
    settings: Settings | None = None,
) -> Any:
    """Construct the agno model for a (possibly provider-prefixed) ``model_id``.

    Provider SDK modules are imported lazily, per branch: a Claude-only run never
    imports ``openai`` or ``google-genai``, and a missing optional SDK fails only
    when that provider is actually selected. ``cache_system_prompt`` is forwarded
    only to Anthropic; other providers ignore it.

    Every OpenAI model, including legacy and custom ids, uses Responses. The
    selected model, reasoning setting, and route never switch it to Chat
    Completions: reasoning and function tools must work together.

    Routing is resolved here rather than by callers: the endpoint and the
    credential are one decision (see ``resolve_route``). An explicit
    ``api_key`` overrides only the credential -- every such caller already
    sources it from ``resolve_api_key``, so it is the same decision re-passed,
    and it must not also suppress the endpoint half.
    """
    route = resolve_route(model_id, settings=settings)
    return _build_model_from_route(
        model_id,
        route,
        api_key=api_key,
        cache_system_prompt=cache_system_prompt,
        reasoning=reasoning,
    )


def _build_model_from_route(
    model_id: str,
    route: "SpendDecision",
    *,
    api_key: str | None = None,
    cache_system_prompt: bool = False,
    reasoning: bool = False,
) -> Any:
    """Build from one already-resolved spend decision without re-evaluation."""
    provider, model = split_provider(model_id)
    reasoning = reasoning and provider_capabilities(model_id).supports_reasoning
    reasoning_effort = _reasoning_effort_for(model_id, provider) if reasoning else None
    key = api_key or route.api_key or None
    base_url = route.sdk_base_url
    if provider == "openai":
        return _build_openai_responses(
            model_id, api_key=key, reasoning=reasoning, base_url=base_url
        )
    if provider == "gemini":
        Gemini = _compatible_gemini_class()
        options = _endpoint_kwargs("gemini", base_url)
        http_options = options.setdefault("client_params", {}).setdefault("http_options", {})
        # google-genai 3 defaults to v1; retain our prior Developer API route
        # for preview models/latest aliases and compatible gateways.
        for name, value in _gemini_api_version_options(agno=True).items():
            http_options.setdefault(name, value)
        http_options["retry_options"] = {"attempts": 1}

        # Gemini treats an unset thinking config as "provider decides" (an
        # automatic, unbounded budget) rather than off, so a non-reasoning agent
        # has to bound it explicitly -- but HOW differs by model generation.
        #
        # Gemini 3 replaced thinking_budget with thinking_level and rejects the
        # budget outright: thinking_budget=0 fails the entire request with 400
        # INVALID_ARGUMENT before any generation, which agno then surfaces as a
        # plain str (the error body) rather than the output_schema. Bound it
        # with thinking_level="low" instead; Gemini 4 still thinks at low.
        # Older ids require model-specific budgets where supported.
        if model.casefold().startswith(("gemini-3", "gemini-4")):
            output_limit = _GEMINI_4_OUTPUT_LIMITS.get(model.casefold())
            if output_limit is not None:
                options["max_output_tokens"] = output_limit
                http_options["timeout"] = 900_000  # SDK uses milliseconds.
            return Gemini(
                id=model,
                api_key=key,
                thinking_level=reasoning_effort if reasoning else "low",
                include_thoughts=reasoning,
                **options,
            )
        # Pre-3 ids have no thinking_level. Only the documented 2.5 Flash
        # family supports disabling thinking; 2.5 Pro has a minimum of 128.
        # Leave unknown/older custom models to their provider's defaults.
        family = model.casefold()
        minimum = (
            128 if family.startswith("gemini-2.5-pro")
            else 0 if family.startswith("gemini-2.5-flash")
            else None
        )
        return Gemini(
            id=model,
            api_key=key,
            thinking_budget=None if reasoning else minimum,
            include_thoughts=reasoning,
            **options,
        )
    if provider == "deepseek":
        return _build_deepseek_responses(
            model_id, api_key=key, reasoning=reasoning, base_url=base_url
        )
    Claude = _compatible_claude_class()

    thinking, output_config = _anthropic_thinking(model, reasoning=reasoning)
    if output_config is not None and reasoning_effort is not None:
        output_config = {"effort": reasoning_effort}
    options = _endpoint_kwargs("anthropic", base_url)
    options.setdefault("client_params", {})["max_retries"] = 0
    return Claude(
        id=model,
        api_key=key,
        cache_system_prompt=cache_system_prompt,
        max_tokens=_anthropic_max_tokens(model, reasoning=reasoning),
        thinking=thinking,
        output_config=output_config,
        # The SDK's default ten-minute timeout rejects a 32K non-streaming
        # request before sending it. Give Haiku's reasoning ceiling fifteen
        # minutes explicitly, retaining room for thinking plus structured output.
        timeout=900.0 if model == "claude-haiku-5-5" and reasoning else None,
        **options,
    )


def build_search_equipped(
    model_id: str,
    mode: SearchMode | None = None,
    *,
    reasoning: bool = False,
    cache_system_prompt: bool = False,
    tool_search: Any | None = None,
    settings: Settings | None = None,
) -> tuple[Any, list[Any]]:
    """Build a model and its search tools for advisor research."""
    resolved_settings = settings or get_settings()
    search_mode = mode or resolved_settings.search_mode
    plan = plan_search(model_id, search_mode)
    if plan.strategy == "none":
        raise ValueError("advisor web search is disabled by search_mode=off")
    route = resolve_route(model_id, settings=resolved_settings)
    api_key = route.api_key or None
    base_url = route.sdk_base_url
    reasoning = reasoning and provider_capabilities(model_id).supports_reasoning

    if plan.strategy == "native_openai":
        return (
            _build_openai_responses(
                model_id, api_key=api_key, reasoning=reasoning, base_url=base_url
            ),
            [OPENAI_WEB_SEARCH_TOOL],
        )
    if plan.strategy == "native_deepseek":
        from resume_tailor_harness.deepseek_search import DeepSeekSearchTools

        search = DeepSeekSearchTools(settings=resolved_settings)
        return (
            _build_deepseek_responses(
                model_id, api_key=api_key, reasoning=reasoning, base_url=base_url
            ),
            # Preserve caller-owned search budgets/backends in auto mode.
            [tool_search]
            if tool_search is not None and search_mode != "native"
            else [search.web_search, search.fetch_web],
        )
    if plan.strategy == "native_gemini":
        # Sub2API implements GenerateContent, not /interactions. Reuse the
        # same native model for search so tools, thinking and routing agree.
        model = _build_model_from_route(model_id, route, reasoning=reasoning)
        model.search = True
        return model, []

    model = _build_model_from_route(
        model_id,
        route,
        api_key=api_key,
        cache_system_prompt=cache_system_prompt,
        reasoning=reasoning,
    )
    if plan.strategy == "native_anthropic":
        return model, [anthropic_web_search_tool(model_id)]
    if plan.strategy == "tool":
        if tool_search is not None:
            return model, [tool_search]
        from agno.tools.duckduckgo import DuckDuckGoTools

        return model, [DuckDuckGoTools()]
    raise AssertionError(f"unhandled search strategy: {plan.strategy}")


def _observe(callback: Callable[[], None] | None) -> None:
    if callback is None:
        return
    try:
        callback()
    except Exception:
        pass


async def acall(
    agent: Runner,
    prompt: str,
    *,
    sem: asyncio.Semaphore,
    on_acquire: Callable[[], None] | None = None,
    on_release: Callable[[], None] | None = None,
    images: tuple[bytes, ...] = (),
) -> Any:
    """Run one agent call, holding a semaphore permit only for its duration."""
    async with sem:
        _observe(on_acquire)
        try:
            if images:
                if not isinstance(agent, ImageRunner):
                    raise TypeError(
                        "Layout review requires an image-capable reviewer adapter and model"
                    )
                return await agent.arun_images(prompt, images)
            return await agent.arun(prompt)
        finally:
            _observe(on_release)


def retry_kwargs() -> dict[str, Any]:
    """agno per-agent retry config, spread into every ``Agent(...)`` we build.

    Retries live in AgentRunner behind the is_transient predicate; agno's own
    bare-``Exception`` retry is disabled so a deterministic failure (auth,
    schema, parse) surfaces after one call instead of 1 + llm_retries.
    """
    return {"retries": 0}


def tool_kwargs() -> dict[str, Any]:
    """Bound tool calls across one complete agno agent run."""
    return {"tool_call_limit": 15}


_TRANSCRIBE_PROVIDERS = tuple(
    spec.id for spec in PROVIDER_SPECS if spec.supports_transcription
)
_SPEECH_PROVIDERS = tuple(spec.id for spec in PROVIDER_SPECS if spec.supports_speech)
_SPEECH_INSTRUCTIONS = (
    "Speak as a professional interviewer. Read the supplied text exactly without "
    "adding or omitting words."
)
_TRANSCRIBE_PROMPT = (
    "Transcribe this audio verbatim. Return only the spoken words as plain text, "
    "with normal punctuation and no commentary."
)
_OPENAI_AUDIO_NAMES = {
    "audio/webm": "audio.webm",
    "audio/ogg": "audio.ogg",
    "audio/mpeg": "audio.mp3",
    "audio/mp4": "audio.mp4",
    "audio/wav": "audio.wav",
    "audio/x-wav": "audio.wav",
}


def transcription_available() -> bool:
    """Whether the configured transcribe model's provider has audio support and a key."""
    settings = get_settings()
    model_id = settings.transcribe_model
    provider, _ = split_provider(model_id)
    return provider in _TRANSCRIBE_PROVIDERS and bool(
        _settings_provider_key(settings, provider).strip()
    )


def transcribe(audio: bytes, mime_type: str, *, model_id: str | None = None) -> str:
    """Transcribe audio via the configured provider. The only audio-SDK seam.

    Claude models cannot accept audio; Gemini uses inline-audio generation and
    OpenAI its transcription API. SDK imports are lazy, per branch.
    """
    settings = get_settings()
    resolved = model_id or settings.transcribe_model
    provider, model = split_provider(resolved)
    if provider not in _TRANSCRIBE_PROVIDERS:
        raise ValueError(f"provider {provider!r} does not support audio transcription")
    key = _settings_provider_key(settings, provider).strip()
    if not key:
        raise ValueError(
            f"no API key configured for transcription provider {provider!r}"
        )
    from resume_tailor_harness.tenancy.limits import (
        enforce_agent_budget,
        selected_key_is_own,
    )
    from resume_tailor_harness.tenancy.spend import SpendGate

    budget_agent = SimpleNamespace(model=SimpleNamespace(id=model, provider=provider))
    enforce_agent_budget(budget_agent)
    own_key = selected_key_is_own(provider, budget_agent)
    if provider == "gemini":
        from google import genai
        from google.genai import types

        # Preserve the pre-3.x Developer API route, including latest aliases.
        api_version = _gemini_api_version_options().get("api_version")
        client = genai.Client(
            api_key=key,
            http_options=types.HttpOptions(api_version=api_version) if api_version else None,
        )
        with llm_call():
            SpendGate().recheck(provider, model, own_key=own_key)
            response = client.models.generate_content(
                model=model,
                contents=[
                    types.Part.from_bytes(data=audio, mime_type=mime_type),
                    _TRANSCRIBE_PROMPT,
                ],
            )
        usage = getattr(response, "usage_metadata", None)
        from resume_tailor_harness.tenancy.costs import MeteredUsage
        from resume_tailor_harness.tenancy.usage import record_direct_usage

        input_tokens = int(getattr(usage, "prompt_token_count", 0) or 0)
        output_tokens = int(getattr(usage, "candidates_token_count", 0) or 0)
        record_direct_usage(
            MeteredUsage(
                provider=provider,
                model=model,
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                cache_read_tokens=int(
                    getattr(usage, "cached_content_token_count", 0) or 0
                ),
                reasoning_tokens=int(getattr(usage, "thoughts_token_count", 0) or 0),
                audio_input_tokens=input_tokens,
                total_tokens=int(getattr(usage, "total_token_count", 0) or 0),
            )
        )
        return (response.text or "").strip()
    import io

    from openai import OpenAI

    from resume_tailor_harness.llm_routing import direct_api_base_url

    client = OpenAI(
        api_key=key,
        base_url=provider_sdk_base_url(
            provider, direct_api_base_url(provider, settings)
        ),
    )
    buffer = io.BytesIO(audio)
    buffer.name = _OPENAI_AUDIO_NAMES.get(mime_type, "audio.webm")
    with llm_call():
        SpendGate().recheck(provider, model, own_key=own_key)
        result = client.audio.transcriptions.create(model=model, file=buffer)
    usage = getattr(result, "usage", None)
    from resume_tailor_harness.tenancy.costs import MeteredUsage
    from resume_tailor_harness.tenancy.usage import record_direct_usage

    input_tokens = int(getattr(usage, "input_tokens", 0) or 0)
    output_tokens = int(getattr(usage, "output_tokens", 0) or 0)
    record_direct_usage(
        MeteredUsage(
            provider=provider,
            model=model,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            audio_input_tokens=input_tokens,
            total_tokens=int(getattr(usage, "total_tokens", 0) or 0),
        )
    )
    return result.text.strip()


def speech_available() -> bool:
    """Whether the configured speech model has a direct OpenAI credential."""

    from resume_tailor_harness import realtime_speech

    settings = get_settings()
    if getattr(settings, "official_audio_enabled", False):
        from resume_tailor_harness.services.official_audio import speech_available as official_available

        return official_available()
    provider, model = split_provider(settings.speech_model)
    return (
        provider in _SPEECH_PROVIDERS
        and bool(_settings_provider_key(settings, provider).strip())
        and (
            not model.startswith("gpt-realtime")
            or (
                realtime_speech.realtime_model(model)
                and realtime_speech.encoder_available()
            )
        )
    )


def synthesize_speech(
    text: str,
    *,
    model_id: str | None = None,
    voice: str | None = None,
) -> bytes:
    """Render canonical interviewer text as MP3 through the configured TTS model.

    Speech is deliberately downstream of the Agno interviewer. The interviewer
    remains provider-neutral and its validated text remains the durable source
    of truth; this seam only reads that text aloud.
    """

    cleaned = text.strip()
    if not cleaned:
        raise ValueError("speech text is empty")
    settings = get_settings()
    resolved = model_id or settings.speech_model
    provider, model = split_provider(resolved)
    if provider not in _SPEECH_PROVIDERS:
        raise ValueError(f"provider {provider!r} does not support speech synthesis")
    api_key = settings.openai_api_key.strip()
    if not api_key:
        raise ValueError(f"no API key configured for speech provider {provider!r}")

    from resume_tailor_harness import realtime_speech
    from resume_tailor_harness.llm_routing import direct_api_base_url
    from resume_tailor_harness.tenancy.limits import (
        enforce_agent_budget,
        selected_key_is_own,
    )
    from resume_tailor_harness.tenancy.spend import SpendGate

    # Speech bypasses subscription routing. Preserve the deployment's paired
    # direct OpenAI endpoint and credential, rather than inheriting a gateway.
    base_url = provider_sdk_base_url(
        provider, direct_api_base_url(provider, settings)
    )
    selected_voice = voice or settings.speech_voice
    if realtime_speech.realtime_model(model):
        from resume_tailor_harness.tenancy.context import current_context
        from resume_tailor_harness.tenancy.usage import record_direct_usage

        if not realtime_speech.encoder_available():
            raise RuntimeError("Realtime speech requires ffmpeg with libmp3lame")
        if not base_url:
            raise RuntimeError("OpenAI Realtime requires a direct base URL")
        # The speech key is already bound from the per-request settings overlay.
        # Do not infer its custody from a previous text/gateway spend decision.
        context = current_context()
        own_key = context is not None and provider in context.own_key_providers
        with llm_call():
            SpendGate().recheck(provider, model, own_key=own_key)
            pcm, response = realtime_speech.render(
                cleaned,
                model=model,
                voice=selected_voice,
                api_key=api_key,
                base_url=base_url,
                instructions=_SPEECH_INSTRUCTIONS,
            )
        if response.get("usage") is not None or response.get("status") == "completed":
            record_direct_usage(
                realtime_speech.metered_usage(model, response),
                own_key=own_key,
                request_id=response.get("id"),
            )
        if response.get("status") != "completed":
            raise RuntimeError("OpenAI Realtime speech did not complete")
        return realtime_speech.pcm_to_mp3(pcm)

    if model.startswith("gpt-realtime"):
        raise ValueError("unsupported OpenAI Realtime speech model")

    from openai import OpenAI

    budget_agent = SimpleNamespace(model=SimpleNamespace(id=model, provider=provider))
    enforce_agent_budget(budget_agent)
    own_key = selected_key_is_own(provider, budget_agent)
    client = OpenAI(
        api_key=api_key,
        base_url=base_url,
    )
    with llm_call():
        SpendGate().recheck(provider, model, own_key=own_key)
        response = client.audio.speech.create(
            model=model,
            voice=selected_voice,
            input=cleaned,
            instructions=_SPEECH_INSTRUCTIONS,
            response_format="mp3",
        )
        return bytes(response.read())
