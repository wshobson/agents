"""Skill text is untrusted, so the model calls that read it get no tools and no local settings."""

import pytest

pytest.importorskip("claude_agent_sdk")

from plugin_eval.layers.judge import query_llm  # noqa: E402
from plugin_eval.layers.monte_carlo import run_simulation  # noqa: E402


@pytest.fixture
def sent_options(monkeypatch):
    """Replace the SDK's query() and record the options each call passes."""
    seen = []

    async def fake_query(*, prompt, options):
        seen.append(options)
        return
        yield  # makes this an async generator

    monkeypatch.setattr("claude_agent_sdk.query", fake_query)
    return seen


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "call",
    [
        lambda: query_llm("prompt", model="claude-sonnet-5"),
        lambda: run_simulation("skill text", "prompt"),
    ],
    ids=["judge", "monte_carlo"],
)
async def test_model_calls_are_isolated(call, sent_options):
    await call()

    [options] = sent_options
    assert options.tools == [], "None leaves every built-in tool on"
    assert options.setting_sources == [], "None loads user and project settings and hooks"
    assert options.strict_mcp_config is True, "False loads the user's MCP servers"
    assert not options.mcp_servers


@pytest.mark.asyncio
async def test_judge_keeps_its_model(sent_options):
    await query_llm("prompt", model="claude-sonnet-5")

    assert sent_options[0].model == "claude-sonnet-5"
