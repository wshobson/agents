"""Check the reference tables against the marketplace and local source files."""

import json
import re
from collections import Counter
from pathlib import Path

from tools.adapters.base import parse_frontmatter

ROOT = Path(__file__).resolve().parents[2]


def table_rows(filename: str, heading: str) -> str:
    text = (ROOT / "docs" / filename).read_text(encoding="utf-8")
    section = text.split(f"\n## {heading}\n", 1)[1].split("\n## ", 1)[0]
    return "\n".join(line for line in section.splitlines() if line.startswith("|"))


def names(rows: str) -> Counter[str]:
    return Counter(re.findall(r"^\|\s*\*\*([^*]+)\*\*\s*\|", rows, re.MULTILINE))


def test_plugin_catalog() -> None:
    marketplace = ROOT / ".claude-plugin" / "marketplace.json"
    plugins = json.loads(marketplace.read_text(encoding="utf-8"))["plugins"]
    rows = table_rows("plugins.md", "Complete Plugin Catalog")
    assert names(rows) == Counter(plugin["name"] for plugin in plugins)


def test_skill_catalog() -> None:
    skills = ROOT.glob("plugins/*/skills/*/SKILL.md")
    rows = table_rows("agent-skills.md", "Skills by Plugin")
    assert names(rows) == Counter(skill.parent.name for skill in skills)


def test_agent_catalog() -> None:
    # Multiple plugins can ship an agent with the same name.
    agents = ROOT.glob("plugins/*/agents/*.md")
    rows = table_rows("agents.md", "Agent Categories")
    # The model follows the link in a separate cell or in parentheses.
    entries = re.findall(r"\]\(\.\./(plugins/[^/]+/agents/[^/)]+\.md)\)\s*[|(]\s*([\w.-]+)", rows)
    expected = []
    for agent in agents:
        metadata, _ = parse_frontmatter(agent.read_text(encoding="utf-8"))
        expected.append((agent.relative_to(ROOT).as_posix(), metadata["model"]))
    assert Counter(entries) == Counter(expected)
