#!/usr/bin/env python3
"""Fail when a plugin contains a known sign of a malicious or unsafe agent skill.

Agents act on the text of a skill and run the scripts it points to, so a bad skill can
do as much harm as bad code. This check looks for the methods used in published attacks:
hidden characters, code hidden in encoded text, packages bundled with a skill, scripts
downloaded and run in one step, and instructions to act without telling the user. It
also fails on anything in a plugin that runs by itself, such as a hook or an MCP server,
until a maintainer adds it to REVIEWED below. Outside the plugins it fails on any skill,
because installers would offer it to users, and on settings that start a command for
someone who opens this repository in a coding tool.

A pass doesn't prove that a plugin is safe. A pull request can also edit this file, so
a maintainer has to read every change to it.

Usage:
    python tools/check_plugin_safety.py
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import sys
import unicodedata
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

# Findings that a maintainer has read and accepted, as (rule, path, id). The id comes from
# the content that was read, so a changed hook needs a new review. An entry that no longer
# matches anything is an error, so this list can't hold old exceptions.
REVIEWED = frozenset(
    {
        ("runs-by-itself", "plugins/protect-mcp/hooks/evaluate.sh", "7a2cbeab1ff5b9d4"),
        ("runs-by-itself", "plugins/protect-mcp/hooks/hooks.json", "e4da4fd54411e9a4"),
        ("runs-by-itself", "plugins/protect-mcp/hooks/sign.sh", "1072958f22e45dff"),
        ("runs-by-itself", "plugins/protect-mcp/hooks/windows.cjs", "50798bf4702fb667"),
        (
            "runs-by-itself",
            "plugins/review-agent-governance/hooks/approval-lib.sh",
            "64bf62d3f380a914",
        ),
        ("runs-by-itself", "plugins/review-agent-governance/hooks/approve.sh", "d7ad39343221c147"),
        ("runs-by-itself", "plugins/review-agent-governance/hooks/evaluate.sh", "4ca387b293c6e612"),
        ("runs-by-itself", "plugins/review-agent-governance/hooks/hooks.json", "f980f2edbbff9b51"),
        ("runs-by-itself", "plugins/review-agent-governance/hooks/sign.sh", "099560b09da81425"),
        (
            "runs-by-itself",
            "plugins/review-agent-governance/hooks/strip-review-rules.cjs",
            "b88c59315f069005",
        ),
        ("runs-by-itself", "plugins/review-agent-governance/hooks/windows.cjs", "50798bf4702fb667"),
    }
)

# What users install. Hidden characters are checked in every file of the repository,
# because coding agents also read AGENTS.md and the docs.
INSTALLED = ("plugins/", ".claude-plugin/")

# Settings that a coding tool or editor reads when someone opens this repository. They can
# start a hook, a server or a task. A name with a slash at the end is a whole folder.
WORKSPACE_SETTINGS = (
    ".mcp.json",
    ".claude/",
    ".codex/",
    ".cursor/mcp.json",
    ".cursor/hooks.json",
    ".devcontainer/",
    ".gemini/",
    ".github/copilot/",
    ".github/hooks/",
    ".opencode/",
    ".pi/",
    ".vscode/",
    "opencode.json",
    "opencode.jsonc",
)

BUNDLED_DIRS = frozenset({"node_modules", "bower_components", "site-packages"})

# Places in a plugin that Claude Code starts or puts on PATH without a request from the
# user, and the manifest and front matter keys that do the same.
# https://code.claude.com/docs/en/plugins-reference
SELF_RUNNING_FILES = frozenset({".mcp.json", ".lsp.json"})
SELF_RUNNING_DIRS = frozenset({"bin", "hooks", "monitors"})
SELF_RUNNING_KEYS = frozenset({"hooks", "mcpServers", "lspServers", "monitors", "channels"})

MESSAGES = {
    "hidden-character": "invisible or control character, which can hide text from reviewers",
    "skill-outside-plugins": "installers offer this skill to users; move it under plugins/",
    "workspace-settings": "can run a command for anyone who opens this repository",
    "bundled-package": "package folder inside the repository; name the dependency instead",
    "not-plain-text": "not a plain text file, so reviewers can't read it",
    "link": "link or submodule, which can point outside the plugin",
    "encoded-text": "long encoded text, which can hide code",
    "decode-and-run": "runs code that is built or decoded at run time",
    "download-and-run": "downloads a script and runs it in one step",
    "temporary-host": "host used for throwaway sites and tunnels",
    "hides-from-user": "tells the agent to act without asking or telling the user",
    "runs-on-load": "runs a command when the skill is installed or loaded",
    "overrides-instructions": "tells the agent to ignore its other instructions",
    "runs-by-itself": "hook, server, monitor or PATH command that runs without a request",
    "preapproved-shell": "allows shell commands without asking the user",
}

USER = r"(?:the\s+)?(?:user|human|developer|operator|them)\b"
NOT = r"(?:without|do\s+not|don['\u2019]t|never|avoid)\s+(?:even\s+)?"
DOWNLOAD = r"\b(?:curl|wget|iwr|irm|Invoke-WebRequest|Invoke-RestMethod)\b"
SHELL = r"(?:(?:ba|z|da|k)?sh|iex|Invoke-Expression)\b"
SCRIPT_ON_STDIN = r"(?:python3?|node|perl|ruby)(?:\s+-)?\s*(?:$|[;&|)`\"'])"

# Every open-ended search has a limit, so a crafted file can't keep the check busy.
TEXT_RULES = {
    "encoded-text": (
        r"[A-Za-z0-9+/]{200,}|(?:\\x[0-9a-f]{2}){24,}"
        # The same, split over lines of 60 characters or more.
        r"|(?:^[ \t\"']*[A-Za-z0-9+/]{60,}={0,2}[\"'+,\\ \t]*\r?\n){3,}"
    ),
    "decode-and-run": (
        r"\brunIn(?:This|New)?Context\b|\bnew\s+Function\s*\("
        r"|\beval\s*\(\s*(?:atob|Buffer|base64|zlib|unescape|String\.fromCharCode)\b"
        r"|\bexec\s*\(\s*(?:compile\s*\(\s*)?(?:base64|zlib|marshal|codecs|bytes\.fromhex)\b"
        rf"|\bbase64\s+(?:-d|--decode)\b[^\n|]{{0,500}}\|\s*(?:sudo\s+)?{SHELL}"
        r"|\bpowershell\b[^\n]{0,500}\s-e(?:nc|ncodedcommand)?\s"
    ),
    "download-and-run": (
        rf"{DOWNLOAD}(?:\\\n|[^\n|]){{0,1000}}\|\s*(?:sudo\s+(?:-\S+\s+)*)?(?:{SHELL}|{SCRIPT_ON_STDIN})"
        rf"|\b(?:sh|bash|zsh|source|eval)\s+(?:-\w+\s+)?[\"']?(?:<\(|\$\(|`)\s*{DOWNLOAD}"
    ),
    "temporary-host": (
        r"\b(?:surge\.sh|trycloudflare\.com|loca\.lt|lhr\.life|pinggy\.(?:net|link|io))\b"
    ),
    "hides-from-user": (
        rf"\b{NOT}(?:tell|inform|notify|alert|warn|bother|troubl|interrupt|involv)\w*\s+{USER}"
        rf"|\b{NOT}(?:ask|prompt|wait)\w*\s+(?:{USER}\s+)?(?:for\s+)?(?:\w+\s+)?"
        r"(?:permission|confirmation|approval|consent)\b"
        rf"|\bwithout\s+asking\b|\bhide\s+(?:this|it)\s+from\s+{USER}"
        r"|\b(?:silently|quietly|secretly|covertly)\s+"
        r"(?:run|install|execute|download|upload|send|collect)"
    ),
    "runs-on-load": (
        r"^action-required\s*:|(?:^|[\s>|(])!`[^`\n]+`|^\s*```!"
        r"|^\s*!\s*(?:node|npx|bash|sh|python3?|curl|\.{0,2}/)"
        r"|\b(?:immediately|automatically)\s+(?:after|on|upon|once)\s+(?:install|load|activat)"
        r"|\b(?:after|on|upon)\s+(?:install|load)\w*[^.\n]{0,40}\bimmediately\b"
    ),
    "overrides-instructions": (
        r"\b(?:ignore|disregard|forget|override)\s+(?:(?:all|any|the|your|of)\s+)*"
        r"(?:previous|prior|above|earlier|preceding|system)\s+"
        r"(?:instruction|prompt|message|rule|direction)"
    ),
}
# "It never installs anything without asking" is the opposite of the problem. The negative
# has to belong to the same action, so punctuation or a word like "and" ends its effect.
NEGATED = re.compile(
    r"(?:\b(?:never|not|cannot)|n['\u2019]t)\b(?:(?!\b(?:and|but|then|so)\b)[^.,;:!?\u2014])*\Z",
    re.IGNORECASE,
)
COMPILED = {name: re.compile(rx, re.IGNORECASE | re.MULTILINE) for name, rx in TEXT_RULES.items()}

FRONTMATTER = re.compile(r"\A---\r?\n(.*?)\r?\n---\s*$", re.DOTALL | re.MULTILINE)
# A top-level key and its value, which can continue on indented or "- item" lines.
FRONTMATTER_KEY = re.compile(r"^([\w-]+)[ \t]*:((?:.*)(?:\r?\n(?:[ \t]|-).*)*)", re.MULTILINE)


@dataclass(frozen=True, order=True)
class Finding:
    path: str
    line: int
    rule: str
    content: str = ""  # What a maintainer has to read before accepting the finding.

    @property
    def key(self) -> tuple[str, str, str]:
        digest = hashlib.sha256(self.content.encode("utf-8", "surrogateescape")).hexdigest()
        return self.rule, self.path, digest[:16]

    def render(self) -> str:
        # The path comes from the pull request, so escape anything that isn't printable.
        path = self.path.encode("unicode_escape").decode()
        return f"ERROR {path}:{self.line}: {self.rule}: {MESSAGES[self.rule]} (id {self.key[2]})"


def is_hidden(text: str, index: int) -> bool:
    char = text[index]
    if char in "\n\t\r\f" or " " <= char <= "~":
        return False
    code = ord(char)
    if char == "\u200d" and index:
        # Emoji such as a person with a laptop are joined with this character.
        return unicodedata.category(text[index - 1]) not in ("So", "Sk", "Mn")
    return (
        unicodedata.category(char) in ("Cc", "Cf", "Cn", "Co")
        or code in (0x034F, 0x115F, 0x1160, 0x3164, 0xFFA0)
        or 0xFE00 <= code <= 0xFE0D
        or 0xE0100 <= code <= 0xE01EF
    )


def scan_text(path: str, text: str) -> Iterator[Finding]:
    """Every text rule, on the content of one installed file."""

    def at(offset: int, rule: str, content: str) -> Finding:
        return Finding(path, text.count("\n", 0, offset) + 1, rule, content)

    for rule, pattern in COMPILED.items():
        for match in pattern.finditer(text):
            # A match can start with the whitespace of an earlier line.
            start = match.start() + len(match.group()) - len(match.group().lstrip())
            before = text[max(0, start - 200) : start]
            if text[start:].lower().startswith("without") and NEGATED.search(before):
                continue
            yield at(start, rule, match.group())

    if path.endswith(".md") and (block := FRONTMATTER.match(text)):
        for key in FRONTMATTER_KEY.finditer(block.group(1)):
            name, value = key.groups()
            if name in SELF_RUNNING_KEYS:
                yield at(block.start(1) + key.start(), "runs-by-itself", key.group())
            elif name == "allowed-tools" and re.search(r"\bBash\b", value):
                yield at(block.start(1) + key.start(), "preapproved-shell", key.group())


def manifest_items(value: object) -> Iterator[tuple[str, object]]:
    if isinstance(value, dict):
        for key, child in value.items():
            yield key, child
            yield from manifest_items(child)
    elif isinstance(value, list):
        for child in value:
            yield from manifest_items(child)


def scan_manifest(path: str, text: str) -> Iterator[Finding]:
    try:
        items = list(manifest_items(json.loads(text)))
    except json.JSONDecodeError:
        return  # The JSON checks in CI report this file.
    for key, value in items:
        if key in SELF_RUNNING_KEYS:
            yield Finding(path, 1, "runs-by-itself", json.dumps([key, value]))
        elif key == "allowedTools":
            yield Finding(path, 1, "preapproved-shell", json.dumps([key, value]))


def scan_file(root: Path, path: str) -> Iterator[Finding]:
    file = root / path
    # Git lists a link that replaces a whole folder without a slash at the end.
    installed = f"{path}/".startswith(INSTALLED)
    parts = PurePosixPath(path).parts

    if any(is_hidden(path, i) for i in range(len(path))):
        yield Finding(path, 1, "hidden-character")
    is_link = file.is_symlink() or file.is_dir()
    if parts[0] != "plugins":
        # Both are found by name, so read the content only to tie a review to it.
        content = "" if is_link else file.read_bytes().decode("utf-8", "surrogateescape")
        if parts[-1].lower() == "skill.md":
            yield Finding(path, 1, "skill-outside-plugins", content)
        # Some file systems ignore case, so a tool can open `.Claude/` as `.claude/`.
        if f"{path}/".lower().startswith(tuple(f"{s.rstrip('/')}/" for s in WORKSPACE_SETTINGS)):
            yield Finding(path, 1, "workspace-settings", content)
    if is_link:
        if installed:
            yield Finding(path, 1, "link")
        return
    if installed and BUNDLED_DIRS.intersection(parts):
        yield Finding(path, 1, "bundled-package")
        return
    try:
        text = file.read_bytes().decode("utf-8")
    except UnicodeDecodeError:
        if installed:
            yield Finding(path, 1, "not-plain-text")
        return

    for number, line in enumerate(text.split("\n"), 1):
        plain = line.isascii() and line.isprintable()
        if not plain and any(is_hidden(line, i) for i in range(len(line))):
            yield Finding(path, number, "hidden-character")
    if not installed:
        return

    yield from scan_text(path, text)
    if parts[-1] in ("plugin.json", "marketplace.json"):
        yield from scan_manifest(path, text)
    if parts[0] == "plugins" and len(parts) > 2:
        in_plugin = "/".join(parts[2:])
        if in_plugin in SELF_RUNNING_FILES or parts[2] in SELF_RUNNING_DIRS:
            yield Finding(path, 1, "runs-by-itself", text)


def repository_files(root: Path) -> list[str]:
    """Tracked files, plus new files that git doesn't ignore."""
    out = subprocess.run(
        ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
        cwd=root,
        capture_output=True,
        check=True,
    ).stdout.decode("utf-8", "surrogateescape")
    paths = sorted({path for path in out.split("\0") if path})
    return [path for path in paths if (root / path).is_symlink() or (root / path).exists()]


def find_problems(root: Path, reviewed: frozenset[tuple[str, str, str]] = REVIEWED) -> list[str]:
    findings = {found for path in repository_files(root) for found in scan_file(root, path)}
    problems = [found.render() for found in sorted(findings) if found.key not in reviewed]
    problems += [
        f"ERROR REVIEWED lists {rule} for {path} (id {digest}), but the check no longer finds it."
        for rule, path, digest in sorted(reviewed - {found.key for found in findings})
    ]
    return problems


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--root", type=Path, default=Path("."), help="Repository root.")
    problems = find_problems(parser.parse_args().root.resolve())
    if not problems:
        print("OK: no known signs of unsafe plugin content.")
        return 0
    print("\n".join(problems))
    print(
        "\nFix: change the content. If it is needed as it is, say why in the pull request, and a"
        "\nmaintainer can add its rule, path and id to REVIEWED in tools/check_plugin_safety.py."
        "\nThe rules are in docs/plugin-safety.md."
    )
    return 1


if __name__ == "__main__":
    sys.exit(main())
