"""Check the documented SLO examples, including their optional promtool check."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

_ROOT = Path(__file__).resolve().parents[2]
_SKILL = _ROOT / "plugins/observability-monitoring/skills/slo-implementation"
_FIXTURE = Path(__file__).with_name("fixtures") / "slo_alert_rules_test.yml"


def _yaml_block(path: Path, heading: str) -> str:
    match = re.search(
        rf"^{re.escape(heading)}\n\n```yaml\n(.*?)\n```",
        path.read_text(),
        re.MULTILINE | re.DOTALL,
    )
    assert match is not None, f"Missing YAML example under {heading} in {path}"
    return match.group(1)


def _example_groups() -> list[dict]:
    groups = []
    for heading in ("### Prometheus Recording Rules", "### SLO Alerting Rules"):
        groups.extend(yaml.safe_load(_yaml_block(_SKILL / "SKILL.md", heading))["groups"])
    groups.append(
        {
            "name": "slo_multi_window_alerts",
            "interval": "1m",
            "rules": yaml.safe_load(
                _yaml_block(_SKILL / "references/details.md", "## Multi-Window Burn Rate Alerts")
            )["rules"],
        }
    )
    return groups


def test_every_alert_burn_rate_has_a_recording_rule() -> None:
    rules = [rule for group in _example_groups() for rule in group["rules"]]
    recorded = {rule["record"] for rule in rules if "record" in rule}
    referenced = {
        metric
        for rule in rules
        if "alert" in rule
        for metric in re.findall(r"slo:http_availability:burn_rate_\d+[mh]", rule["expr"])
    }
    assert referenced <= recorded, f"Missing recording rules: {sorted(referenced - recorded)}"


def test_slo_implement_records_every_series_it_uses() -> None:
    text = (_ROOT / "plugins/observability-monitoring/commands/slo-implement.md").read_text()
    missing = set(re.findall(r"service:\w+", text)) - set(
        re.findall(r"record: (service:\w+)", text)
    )
    assert not missing, f"Missing recording rules: {sorted(missing)}"


def test_documented_slo_burn_alerts_with_promtool(tmp_path: Path) -> None:
    promtool = os.environ.get("PROMTOOL") or shutil.which("promtool")
    if not promtool:
        pytest.skip("promtool not installed; set PROMTOOL to run the documented alert check")

    (tmp_path / "rules.yml").write_text(yaml.safe_dump({"groups": _example_groups()}))
    shutil.copyfile(_FIXTURE, tmp_path / "test.yml")
    result = subprocess.run(
        [promtool, "test", "rules", "test.yml"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0, f"{result.stdout}\n{result.stderr}"
