"""Shared helpers for calling the Claude Agent SDK and reading its message streams.

Both the judge and Monte Carlo layers send untrusted skill text through `query()`
and consume the same message stream (assistant text blocks + a terminal result
message). This centralizes both so the two layers can't drift.
"""

from __future__ import annotations

from typing import Any, NamedTuple


def isolated_options(model: str | None = None) -> Any:
    """SDK options for a call whose prompt holds untrusted skill text.

    `tools=[]` removes the built-in tools. `allowed_tools=[]` would not: it only
    lists the tools that skip the permission prompt. The other two options keep out
    the user's and project's settings, hooks, plugins, CLAUDE.md, and MCP servers.
    """
    from claude_agent_sdk import ClaudeAgentOptions  # type: ignore[import-untyped]

    return ClaudeAgentOptions(model=model, tools=[], setting_sources=[], strict_mcp_config=True)


class SdkOutput(NamedTuple):
    """Extracted view of one SDK message stream."""

    text: str  # concatenated assistant TextBlock text
    result: str | None  # ResultMessage.result, if present (fallback text)
    errored: bool  # a ResultMessage reported is_error
    usage: dict[str, Any] | None  # ResultMessage.usage, if it was a dict
    model: str | None  # AssistantMessage.model, if any assistant turn occurred


def collect_sdk_output(messages: list) -> SdkOutput:
    """Walk SDK messages → assistant text, result fallback, error flag, usage, model."""
    from claude_agent_sdk import (  # type: ignore[import-untyped]
        AssistantMessage,
        ResultMessage,
        TextBlock,
    )

    text = ""
    result: str | None = None
    errored = False
    usage: dict[str, Any] | None = None
    model: str | None = None
    for message in messages:
        if isinstance(message, AssistantMessage):
            model = message.model
            for block in message.content:
                if isinstance(block, TextBlock):
                    text += block.text
        elif isinstance(message, ResultMessage):
            if message.is_error:
                errored = True
            if message.result:
                result = message.result
            if isinstance(message.usage, dict):
                usage = message.usage
    return SdkOutput(text=text, result=result, errored=errored, usage=usage, model=model)


def usage_total_tokens(usage: dict[str, Any] | None) -> int:
    """Total token count from an SDK usage dict.

    The SDK's `usage` exposes separate `*_tokens` fields (input/output/cache),
    not a single `total_tokens`. Prefer an explicit `total_tokens` if a future
    SDK provides one, otherwise sum the component `*_tokens` fields.
    """
    if not usage:
        return 0
    total = usage.get("total_tokens")
    if isinstance(total, int):
        return total
    return sum(n for k, n in usage.items() if k.endswith("_tokens") and isinstance(n, int))
