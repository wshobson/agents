"""Parse the Python, bash, JSON and YAML examples in the plugins. Nothing is executed.

This finds examples that can't run as written, such as a missing quote. It can't tell
whether an example that parses is correct.
"""

import ast
import json
import re
import subprocess
import textwrap
import warnings
from collections.abc import Iterator
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
LANGUAGES = {
    "python": "python",
    "py": "python",
    "bash": "bash",
    "sh": "bash",
    "shell": "bash",
    "json": "json",
    "yaml": "yaml",
    "yml": "yaml",
}

# Blocks that don't parse today, per file. Most have the wrong language label or a code
# fence inside a code fence. When you fix one, lower its number or remove the line.
# Don't add a line for a new example. Fix the example or its label.
KNOWN: dict[str, int] = {
    "plugins/api-testing-observability/commands/api-mock.md": 2,
    "plugins/backend-development/skills/api-design-principles/references/rest-best-practices.md": 3,
    "plugins/code-documentation/commands/code-explain.md": 2,
    "plugins/code-documentation/commands/doc-generate.md": 1,
    "plugins/code-refactoring/commands/refactor-clean.md": 5,
    "plugins/codebase-cleanup/commands/refactor-clean.md": 5,
    "plugins/comprehensive-review/commands/pr-enhance.md": 1,
    "plugins/conductor/commands/new-track.md": 1,
    "plugins/conductor/commands/status.md": 1,
    "plugins/developer-essentials/skills/monorepo-management/references/details.md": 2,
    "plugins/documentation-generation/commands/doc-generate.md": 1,
    "plugins/documentation-generation/skills/changelog-automation/SKILL.md": 1,
    "plugins/framework-migration/commands/deps-upgrade.md": 1,
    "plugins/git-pr-workflows/commands/pr-enhance.md": 1,
    "plugins/llm-application-dev/commands/prompt-optimize.md": 1,
    "plugins/llm-finetuning/skills/vision-sft/references/collators-and-pitfalls.md": 1,
    "plugins/python-development/commands/python-scaffold.md": 1,
    "plugins/reverse-engineering/agents/reverse-engineer.md": 1,
    "plugins/reverse-engineering/skills/anti-reversing-techniques/references/details.md": 1,
    "plugins/security-compliance/commands/compliance-check.md": 1,
    "plugins/shell-scripting/skills/shellcheck-configuration/references/details.md": 3,
    "plugins/team-collaboration/commands/issue.md": 1,
    "plugins/ui-design/commands/design-system-setup.md": 2,
}

_FENCE = re.compile(r"^([ \t>]*)(`{3,}|~{3,})[ \t]*([\w+-]*)[^`]*$")


def _examples(text: str) -> Iterator[tuple[str, int, str]]:
    """Yield (language, first line number, body) for each fenced block to check."""
    lines = text.split("\n")
    i = 0
    while i < len(lines):
        opening = _FENCE.match(lines[i])
        i += 1
        if not opening:
            continue
        quote, fence, label = opening[1].count(">"), opening[2], opening[3].lower()
        closing = re.compile(rf"^[ \t>]*{re.escape(fence[0])}{{{len(fence)},}}[ \t]*$")
        start = i
        while i < len(lines) and not closing.match(lines[i]):
            i += 1
        if label in LANGUAGES:
            body = [re.sub(rf"^(?:[ \t]*> ?){{{quote}}}", "", line) for line in lines[start:i]]
            yield LANGUAGES[label], start + 1, textwrap.dedent("\n".join(body))
        i += 1


def _error(language: str, body: str) -> str | None:
    """The parse error for one example, or None when it parses."""
    if language == "python":
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", SyntaxWarning)
                try:
                    ast.parse(body)
                except SyntaxError:  # allow a snippet with a bare `await` or `return`
                    ast.parse("async def _():\n" + textwrap.indent(body, " "))
        except SyntaxError as error:
            return error.msg
    elif language == "bash":
        # `<name>` is a placeholder, and `@test "..." {` is how a bats test starts.
        # `<<EOF > file` and `<in.txt >out.txt` aren't placeholders.
        body = re.sub(r"(?<!<)<[A-Za-z](?:[^<>\n]*[^<>\s])?>", "X", body)
        body = re.sub(r"^@test .*\{$", "_test() {", body, flags=re.M)
        result = subprocess.run(["bash", "-n"], input=body, text=True, capture_output=True)
        if result.returncode:
            return result.stderr.strip().split("\n")[0]
    elif language == "json":
        # Config files have comments, and one block can hold several files or records.
        body = re.sub(r"^\s*//.*$", "", body, flags=re.M).strip()
        try:
            while body:
                _, end = json.JSONDecoder().raw_decode(body)
                body = body[end:].lstrip()
        except json.JSONDecodeError as error:
            return str(error)
    elif language == "yaml" and "{{" not in body:  # Helm templates aren't YAML yet
        try:
            list(yaml.compose_all(body, Loader=yaml.SafeLoader))
        except yaml.YAMLError as error:
            return str(error).split("\n")[0]
    return None


def test_plugin_examples_parse() -> None:
    failures: dict[str, list[str]] = {}
    for path in sorted((ROOT / "plugins").glob("*/*/**/*.md")):
        name = path.relative_to(ROOT).as_posix()
        if path.relative_to(ROOT).parts[2] not in {"skills", "agents", "commands"}:
            continue
        for language, line, body in _examples(path.read_text(encoding="utf-8")):
            if error := _error(language, body):
                failures.setdefault(name, []).append(f"{name}:{line} [{language}] {error}")

    changed = [
        f"{name}: expected {KNOWN.get(name, 0)} blocks that don't parse, found {len(found)}\n  "
        + "\n  ".join(found)
        for name in sorted(KNOWN.keys() | failures.keys())
        if len(found := failures.get(name, [])) != KNOWN.get(name, 0)
    ]
    assert not changed, "\n".join(changed)


@pytest.mark.parametrize(
    ("language", "body"),
    [
        ("python", "x = {'v2': metrics.get(metric')}"),
        ("bash", "jira issues list --assignee currentUser()"),
        ("json", '{"total": N}'),
        ("yaml", "a: 1\n- b"),
    ],
)
def test_broken_example_is_reported(language: str, body: str) -> None:
    assert _error(language, body)


@pytest.mark.parametrize(
    ("language", "body"),
    [
        ("python", "result = await client.get(url)\nreturn result"),
        ("bash", "ping -c 5 <known-local-target>"),
        ("bash", "cat <<EOF > a.yaml\ndescription: Don't\nEOF"),
        ("bash", "while read -r x; do echo; done <in.txt >out.txt"),
        ("bash", '@test "adds" {\n  run add 1 2\n}'),
        ("json", '// turbo.json\n{"tasks": {}}\n\n// nx.json\n{"plugins": []}'),
        ("yaml", 'name: {{ include "app.fullname" . }}'),
        ("yaml", "a: 1\n---\nb: !Ref c"),
    ],
)
def test_normal_example_is_accepted(language: str, body: str) -> None:
    assert _error(language, body) is None


def test_example_ends_at_the_matching_fence() -> None:
    text = "````python\ns = '''\n```json\n'''\n````\n```sh\nls\n```\n"
    assert list(_examples(text)) == [("python", 2, "s = '''\n```json\n'''"), ("bash", 7, "ls")]


def test_quote_marks_are_removed() -> None:
    assert list(_examples("> ```python\n> if x:\n>     y()\n>\n> ```\n")) == [
        ("python", 2, "if x:\n    y()\n")
    ]
