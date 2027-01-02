"""Run the documented block-no-verify setup script against existing settings files."""

import json
import re
import subprocess
import tempfile
from pathlib import Path

SKILL = (
    Path(__file__).resolve().parents[2]
    / "plugins/block-no-verify/skills/block-no-verify-hook/SKILL.md"
)


def _install(project: Path) -> subprocess.CompletedProcess[str]:
    match = re.search(r"^## Installation\n.*?```bash\n(.*?)```", SKILL.read_text(), re.M | re.S)
    assert match is not None
    # Run the script from a file, not `bash -c <text>`: on Windows, the command line that
    # subprocess builds rewrites the backslashes in the script's quoted text.
    with tempfile.TemporaryDirectory() as scripts:
        script = Path(scripts) / "install.sh"
        script.write_text(match[1], encoding="utf-8", newline="\n")
        return subprocess.run(["bash", str(script)], cwd=project, capture_output=True, text=True)


def _documented_hook() -> dict:
    match = re.search(r"^### Configuration\n.*?```json\n(.*?)```", SKILL.read_text(), re.M | re.S)
    assert match is not None
    return json.loads(match[1])["hooks"]["PreToolUse"][0]


def test_install_keeps_existing_settings(tmp_path: Path) -> None:
    other = {"matcher": "Write", "hooks": [{"type": "command", "command": "true"}]}
    before = {
        "permissions": {"deny": ["Read(./.env)"]},
        "hooks": {"PreToolUse": [other], "Stop": []},
    }
    settings = tmp_path / ".claude/settings.json"
    settings.parent.mkdir()
    settings.write_text(json.dumps(before))

    for _ in range(2):  # the second run must not add the hook again
        result = _install(tmp_path)
        assert result.returncode == 0, result.stderr

    after = json.loads(settings.read_text())
    assert after["permissions"] == before["permissions"]
    assert after["hooks"] == {"PreToolUse": [other, _documented_hook()], "Stop": []}


def test_install_creates_missing_settings(tmp_path: Path) -> None:
    result = _install(tmp_path)

    assert result.returncode == 0, result.stderr
    after = json.loads((tmp_path / ".claude/settings.json").read_text())
    assert after == {"hooks": {"PreToolUse": [_documented_hook()]}}


def test_install_leaves_invalid_settings_alone(tmp_path: Path) -> None:
    settings = tmp_path / ".claude/settings.json"
    settings.parent.mkdir()
    settings.write_text('{"permissions": {},}')

    assert _install(tmp_path).returncode != 0
    assert settings.read_text() == '{"permissions": {},}'
