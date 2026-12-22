import asyncio

import pytest

from resume_tailor_harness.config import Settings
from resume_tailor_harness.h1b.mcp import (
    H1B_INCLUDE_TOOLS,
    H1BResultTooLarge,
    build_h1b_tools,
    bounded_h1b_result,
    h1b_tools,
)


class FakeMCP:
    instances = []

    def __init__(self, **kwargs):
        self.kwargs = kwargs
        self.connected = 0
        self.closed = 0
        self.include_tools = kwargs["include_tools"]
        self.tool_name_prefix = kwargs["tool_name_prefix"]
        type(self).instances.append(self)

    async def connect(self):
        self.connected += 1

    async def close(self):
        self.closed += 1


def _settings():
    return Settings(
        _env_file=None,  # type: ignore[call-arg]
        h1b_mcp_enabled=True,
        h1b_mcp_transport="stdio",
        h1b_mcp_command="h1b-server",
    )


def test_toolkit_exposes_only_prefixed_read_tools():
    FakeMCP.instances.clear()

    async def run():
        async with h1b_tools(_settings(), mcp_type=FakeMCP) as tools:
            assert tools.include_tools == H1B_INCLUDE_TOOLS
            assert tools.tool_name_prefix == "h1b"
            assert tools.kwargs["transport"] == "stdio"

    asyncio.run(run())
    assert FakeMCP.instances[0].connected == 1
    assert FakeMCP.instances[0].closed == 1


def test_failed_connect_surfaces_its_own_error_without_closing():
    """A close that never had a connection masks the transport error with its own."""

    class FailingMCP(FakeMCP):
        async def connect(self):
            self.connected += 1
            raise RuntimeError("startup")

        async def close(self):
            raise RuntimeError("close of an unopened stream")

    async def run():
        with pytest.raises(RuntimeError, match="startup"):
            async with h1b_tools(_settings(), mcp_type=FailingMCP):
                pass

    asyncio.run(run())
    assert FailingMCP.instances[-1].closed == 0


def test_result_hook_truncates_oversized_payload_into_an_observation():
    """The loop's contract is that every tool call gets a result, even a denial."""
    hook = bounded_h1b_result(4)

    async def run():
        return await hook(lambda **_: "123456789", {})

    result = asyncio.run(run())

    assert result["truncated"] is True
    assert result["code"] == H1BResultTooLarge.code
    assert len(result["data"]) == 4
    assert "over the 4-character limit" in result["reason"]


def test_result_hook_passes_a_payload_inside_the_limit_through_untouched():
    hook = bounded_h1b_result(1_000)

    result = asyncio.run(hook(lambda **_: {"filings": 3}, {}))

    assert result == {"filings": 3}


def test_result_hook_runs_through_agno_async_tool_dispatch():
    from agno.tools.function import Function, FunctionCall

    async def provider(company_name: str):
        return {"company_name": company_name}

    async def run():
        function = Function(
            name="h1b_get_company_stats",
            entrypoint=provider,
            tool_hooks=[bounded_h1b_result(1_000)],
        )
        call = FunctionCall(
            function=function,
            arguments={"company_name": "Torc Robotics"},
        )

        result = await call.aexecute()

        assert result.status == "success"
        assert result.error is None
        assert result.result == {"company_name": "Torc Robotics"}

    asyncio.run(run())


def test_real_agno_mcp_toolkit_accepts_the_h1b_configuration():
    from agno.tools.mcp import MCPTools

    settings = _settings().model_copy(update={"h1b_mcp_command": "python -c pass"})
    tools = build_h1b_tools(settings)

    assert isinstance(tools, MCPTools)
    assert tools.include_tools == H1B_INCLUDE_TOOLS
    assert tools.tool_name_prefix == "h1b"


@pytest.mark.parametrize("has_trend", [True, False])
def test_health_probe_requires_the_full_application_allowlist(monkeypatch, capsys, has_trend):
    from scripts import check_h1b_mcp

    class ProbeMCP(FakeMCP):
        async def connect(self):
            await super().connect()
            self.initialized = True
            self.functions = {
                f"h1b_{name}": object()
                for name in self.include_tools
                if has_trend or name != "get_company_sponsorship_trend"
            }

    monkeypatch.setattr(check_h1b_mcp, "MCPTools", ProbeMCP)
    code = check_h1b_mcp.main(["--url", "http://127.0.0.1:8001/mcp"])
    output = capsys.readouterr()
    probe = ProbeMCP.instances[-1]
    assert set(probe.include_tools) == set(H1B_INCLUDE_TOOLS)
    assert probe.closed == 1
    if has_trend:
        assert code == 0
        assert "get_company_sponsorship_trend" in output.out
    else:
        assert code == 1
        assert "required tools are missing: get_company_sponsorship_trend" in output.err


def test_health_probe_rejects_incomplete_handshake(monkeypatch, capsys):
    from scripts import check_h1b_mcp

    class UninitializedMCP(FakeMCP):
        initialized = False

    monkeypatch.setattr(check_h1b_mcp, "MCPTools", UninitializedMCP)
    assert check_h1b_mcp.main(["--url", "http://127.0.0.1:8001/mcp"]) == 1
    assert "handshake or tool discovery did not complete" in capsys.readouterr().err
