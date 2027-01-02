"""Check the Temporal Python content names APIs the Python SDK actually exposes."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

_PLUGIN = Path(__file__).resolve().parents[2] / "plugins/backend-development"
_AGENT_DOC = _PLUGIN / "agents/temporal-python-pro.md"
_ORCHESTRATION_SKILL = _PLUGIN / "skills/workflow-orchestration-patterns/SKILL.md"
_ORCHESTRATION_DETAILS = _PLUGIN / "skills/workflow-orchestration-patterns/references/details.md"
_REPLAY_DOC = _PLUGIN / "skills/temporal-python-testing/resources/replay-testing.md"

# Names the `workflow` module of the Temporal Python SDK exposes, checked against
# temporalio 1.38.0. Content may only call these. `workflow.get_version()` is the
# Java, Go and TypeScript spelling and does not exist in the Python SDK, which uses
# `workflow.patched()` and `workflow.deprecate_patch()`.
_WORKFLOW_MODULE_API = frozenset(
    {
        "deprecate_patch",
        "execute_activity",
        "execute_child_workflow",
        "info",
        "instance",
        "logger",
        "now",
        "patched",
        "random",
        "sleep",
        "start_activity",
        "start_child_workflow",
        "uuid4",
        "wait_condition",
    }
)

_WORKFLOW_CALL = re.compile(r"\bworkflow\.([a-z_]+)\(")


def _plugin_docs() -> list[Path]:
    return sorted(_PLUGIN.rglob("*.md"))


def _bullets(path: Path, heading: str) -> list[str]:
    text = path.read_text()
    start = text.index(heading) + len(heading)
    end = text.find("\n\n**", start)
    section = text[start:] if end == -1 else text[start:end]
    return [line.strip() for line in section.splitlines() if line.strip().startswith("- ")]


@pytest.mark.parametrize("path", _plugin_docs(), ids=lambda p: p.name)
def test_documented_workflow_calls_exist_in_the_python_sdk(path: Path) -> None:
    unknown = set(_WORKFLOW_CALL.findall(path.read_text())) - _WORKFLOW_MODULE_API
    assert not unknown, (
        f"{path.relative_to(_PLUGIN)} calls {sorted(unknown)}, which temporalio.workflow does not "
        "expose. The Python SDK versions workflows with workflow.patched() and "
        "workflow.deprecate_patch()."
    )


def test_versioning_docs_use_the_patch_api() -> None:
    for path in (_ORCHESTRATION_DETAILS, _REPLAY_DOC):
        assert "workflow.patched(" in path.read_text(), f"{path.name} lost the patched() example"


def test_workflow_pitfalls_do_not_ban_async() -> None:
    violations = _bullets(_ORCHESTRATION_SKILL, "**Workflow Violations**:")
    assert violations, "missing the workflow violations list"
    async_violations = [line for line in violations if "async" in line.split("(")[0].lower()]
    assert not async_violations, (
        "Python workflows are written as `async def`, so async work is not a violation: "
        f"{async_violations}"
    )


def test_determinism_rules_allow_asyncio_locks() -> None:
    text = _AGENT_DOC.read_text()
    banned = [line for line in text.splitlines() if line.startswith("- No threading")]
    assert banned, "missing the determinism rule that bans threading"
    for line in banned:
        lowered = line.lower()
        assert "asyncio.lock" in lowered and "asyncio.semaphore" in lowered, (
            f"The rule has to name the primitives the SDK allows: {line!r}"
        )
        assert "fine" in lowered or "allowed" in lowered, (
            f"The rule has to grant the permission, not only mention the names: {line!r}"
        )
        assert "banned" not in lowered and "prohibited" not in lowered, (
            f"The rule must not ban the primitives the SDK allows: {line!r}"
        )


def test_allowlist_matches_the_installed_sdk() -> None:
    sdk_workflow = pytest.importorskip("temporalio.workflow")
    missing = {name for name in _WORKFLOW_MODULE_API if not hasattr(sdk_workflow, name)}
    assert not missing, f"allowlisted names absent from the installed SDK: {sorted(missing)}"
