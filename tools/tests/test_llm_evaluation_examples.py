"""Check the regression gate shipped in the llm-evaluation reference."""

import math
import re
from pathlib import Path
from typing import Any

import pytest

_REFERENCE = (
    Path(__file__).resolve().parents[2]
    / "plugins/llm-application-dev/skills/llm-evaluation/references/details.md"
)


def _detector() -> Any:
    match = re.search(
        r"^### Regression Detection\n\n```python\n(.*?)\n```", _REFERENCE.read_text(), re.M | re.S
    )
    assert match is not None
    namespace: dict[str, Any] = {}
    exec(match[1], namespace)
    return namespace["RegressionDetector"]


@pytest.mark.parametrize(
    ("baseline", "current", "failed"),
    [
        pytest.param({"accuracy": 0.90}, {"accuracy": 0.80}, ["accuracy"], id="score-drops"),
        pytest.param({"accuracy": 0.90}, {}, ["accuracy"], id="score-missing"),
        pytest.param({"accuracy": 0.90}, {"accuracy": math.nan}, ["accuracy"], id="score-nan"),
        pytest.param({"toxicity": 0.02}, {"toxicity": 0.40}, ["toxicity"], id="toxicity-rises"),
        pytest.param({"toxicity": 0.0}, {"toxicity": 0.40}, ["toxicity"], id="rises-from-zero"),
        pytest.param({"log_prob": -1.0}, {"log_prob": -2.0}, ["log_prob"], id="negative-drops"),
        pytest.param({"accuracy": 0.90}, {"accuracy": 0.87}, [], id="within-threshold"),
        pytest.param({"accuracy": 1.0}, {"accuracy": 0.95}, [], id="at-threshold"),
        pytest.param({"accuracy": 1.0}, {"accuracy": 0.949}, ["accuracy"], id="over-threshold"),
        pytest.param({"accuracy": 0.90}, {"accuracy": 0.99}, [], id="score-rises"),
        pytest.param({"toxicity": 0.40}, {"toxicity": 0.02}, [], id="toxicity-falls"),
        pytest.param({"toxicity": 0.0}, {"toxicity": 0.0}, [], id="stays-zero"),
    ],
)
def test_regression_gate(
    baseline: dict[str, float], current: dict[str, float], failed: list[str]
) -> None:
    detector = _detector()(baseline, threshold=0.05, lower_is_better={"toxicity"})

    result = detector.check_for_regression(current)

    assert [r.metric for r in result["regressions"]] == failed
    assert result["has_regression"] is bool(failed)
