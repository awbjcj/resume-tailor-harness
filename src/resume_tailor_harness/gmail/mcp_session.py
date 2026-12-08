"""The SDK owns protocol negotiation, tool discovery, response validation and stream cancellation."""

import logging
from contextlib import asynccontextmanager, contextmanager
from contextvars import ContextVar
from functools import partial

import httpx2
from anyio.from_thread import start_blocking_portal
from mcp import Client, types
from mcp.client.streamable_http import streamable_http_client
from mcp.shared.exceptions import MCPError

from resume_tailor_harness.gmail.errors import GmailApiError

_handling_mail = ContextVar("handling_workspace_mail", default=False)


def _sdk_log_allowed(record: logging.LogRecord) -> bool:
    # The SDK's debug and parse-error records can contain complete RPC payloads.
    return not _handling_mail.get()


for _logger_name in (
    "client",
    "mcp.client.streamable_http",
    "mcp.client.client",
    "mcp.shared.dispatcher",
    "mcp.shared.direct_dispatcher",
    "mcp.shared.jsonrpc_dispatcher",
):
    logging.getLogger(_logger_name).addFilter(_sdk_log_allowed)


@contextmanager
def _private_session():
    token = _handling_mail.set(True)
    try:
        yield
    finally:
        _handling_mail.reset(token)


class RequestFailure(Exception):
    def __init__(self, status: int, retry_after: str | None, *, protocol=False):
        self.status, self.retry_after, self.protocol = status, retry_after, protocol


class WorkspaceSession:
    def __init__(self, client, portal, status, budget, background):
        self.client, self.portal, self.status = client, portal, status
        self.budget, self.background = budget, background
        self.schemas = None

    def invoke(self, tool, arguments, approval, *, approval_choice="ALLOW_ONCE"):
        self.status.clear()
        try:
            if self.schemas is None:
                schemas = {}
                cursor = None
                seen = set()
                while True:
                    self.budget.reserve("tools/list", self.background)
                    page = self.portal.call(
                        partial(self.client.list_tools, cursor=cursor)
                    )
                    schemas.update({t.name: t.input_schema for t in page.tools})
                    cursor = page.next_cursor
                    if not cursor:
                        break
                    if cursor in seen or len(seen) >= 32:
                        raise GmailApiError("Gmail returned an invalid tool directory.")
                    seen.add(cursor)
                self.schemas = schemas
            schema = self.schemas.get(tool)
            if (
                schema is None
                or not set(arguments) <= schema.get("properties", {}).keys()
                or not set(schema.get("required", [])) <= arguments.keys()
            ):
                raise GmailApiError(
                    "The required Gmail tool or its parameters are unavailable."
                )
            inputs = None
            state = None
            if approval and approval[0] == tool:
                state = approval[1]
                inputs = {
                    "approval_choice": types.ElicitResult(
                        action="accept", content={"approval_choice": approval_choice}
                    )
                }
            self.status.clear()
            day = self.budget.reserve(tool, self.background)
            result = self.portal.call(
                partial(
                    self.client.session.call_tool,
                    tool,
                    arguments,
                    allow_input_required=True,
                    input_responses=inputs,
                    request_state=state,
                    read_timeout_seconds=30,
                )
            )
            if isinstance(result, types.CallToolResult) and not result.is_error:
                self.budget.completed(day, tool)
            return result.model_dump(by_alias=True, exclude_none=True)
        except GmailApiError:
            raise
        except Exception as exc:
            status = self.status.get("code", 0)
            raise RequestFailure(
                status,
                self.status.get("retry"),
                protocol=isinstance(exc, MCPError) and 200 <= status < 300,
            ) from None


@contextmanager
def open_session(endpoint, token, budget, background, http_transport=None):
    # The documented 2026-07-28 stateless version uses request metadata instead
    # of the legacy initialize RPC. Keep one connection per operation/tenant.
    status = {}

    async def observed(response):
        status.update(
            code=response.status_code, retry=response.headers.get("Retry-After")
        )

    async def cancel_form(context, params):
        return types.ElicitResult(action="cancel")

    @asynccontextmanager
    async def open_client():
        async with httpx2.AsyncClient(
            headers={"Authorization": f"Bearer {token}"},
            event_hooks={"response": [observed]},
            timeout=30,
            transport=http_transport,
        ) as http:
            async with Client(
                streamable_http_client(endpoint, http_client=http),
                mode="2026-07-28",
                client_info=types.Implementation(name="Resume Tailor", version="1"),
                read_timeout_seconds=30,
                elicitation_callback=cancel_form,
                cache=None,
            ) as client:
                yield client

    with _private_session(), start_blocking_portal() as portal:
        manager = portal.wrap_async_context_manager(open_client())
        try:
            client = manager.__enter__()
        except Exception:
            raise GmailApiError("Could not start the Gmail MCP session.") from None
        try:
            yield WorkspaceSession(client, portal, status, budget, background)
        finally:
            # A failed SDK task group can repeat a wire error on exit. Preserve
            # the already-classified operation result and redact provider data.
            try:
                manager.__exit__(None, None, None)
            except Exception:
                logging.getLogger(__name__).warning(
                    "Gmail MCP connection closed after a transport error"
                )
