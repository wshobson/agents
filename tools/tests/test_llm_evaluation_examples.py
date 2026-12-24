"""Check the pairwise judge and regression gate shipped in the llm-evaluation reference."""

import asyncio
import json
import math
import re
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

_REFERENCE = (
    Path(__file__).resolve().parents[2]
    / "plugins/llm-application-dev/skills/llm-evaluation/references/details.md"
)


def _example(heading: str, **names: Any) -> dict[str, Any]:
    match = re.search(
        rf"^### {heading}\n(?:(?!^#).)*?^```python\n(.*?)\n```",
        _REFERENCE.read_text(),
        re.M | re.S,
    )
    assert match is not None
    namespace: dict[str, Any] = dict(names)
    exec(match[1], namespace)
    return namespace


def _compare(judge: Callable[[str, str], str], response_a: str, response_b: str) -> Any:
    """Run the documented comparison. The judge sees only what the prompt lists as A and B."""

    def create(**request: Any) -> SimpleNamespace:
        prompt = request["messages"][0]["content"]
        shown = re.search(r"^Response A: (.*?)\n\nResponse B: (.*?)\n\n", prompt, re.M | re.S)
        assert shown is not None
        # Current models can put a thinking block, which has no text, before the answer
        thinking = SimpleNamespace(type="thinking", thinking="")
        answer = SimpleNamespace(type="text", text=judge(shown[1], shown[2]))
        return SimpleNamespace(content=[thinking, answer])

    client = SimpleNamespace(messages=SimpleNamespace(create=create))
    example = _example("Pairwise Comparison", Anthropic=lambda: client, json=json)
    return asyncio.run(example["compare_responses"]("Capital of France?", response_a, response_b))


def _verdict(winner: str, confidence: int = 9) -> str:
    return json.dumps({"winner": winner, "reasoning": "stub", "confidence": confidence})


def _fair(a: str, b: str) -> str:
    if ("Paris" in a) == ("Paris" in b):
        return _verdict("tie")
    return _verdict("A", 9) if "Paris" in a else _verdict("B", 6)


def _tie_unless_right_is_first(a: str, b: str) -> str:
    return _verdict("A" if "Paris" in a else "tie")


@pytest.mark.parametrize(
    ("judge", "response_a", "response_b", "winner", "confidence"),
    [
        pytest.param(lambda a, b: _verdict("A"), "Lyon", "Paris", "tie", 1, id="always-first"),
        pytest.param(lambda a, b: _verdict("B"), "Paris", "Lyon", "tie", 1, id="always-second"),
        pytest.param(_tie_unless_right_is_first, "Paris", "Lyon", "tie", 1, id="win-then-tie"),
        pytest.param(_tie_unless_right_is_first, "Lyon", "Paris", "tie", 1, id="tie-then-win"),
        pytest.param(_fair, "Paris", "Lyon", "A", 6, id="fair-right-first"),
        pytest.param(_fair, "Lyon", "Paris", "B", 6, id="fair-right-second"),
        pytest.param(_fair, "Paris", "It is Paris", "tie", 9, id="fair-both-right"),
    ],
)
def test_pairwise_win_needs_both_orders(
    judge: Callable[[str, str], str],
    response_a: str,
    response_b: str,
    winner: str,
    confidence: int,
) -> None:
    result = _compare(judge, response_a, response_b)

    assert (result.winner, result.confidence) == (winner, confidence)


@pytest.mark.parametrize("unreadable_when_first", ["Paris", "Lyon"])
@pytest.mark.parametrize(
    "reply", ["Both are fine.", _verdict("C")], ids=["not-json", "unknown-winner"]
)
def test_unreadable_judge_reply_is_an_error(unreadable_when_first: str, reply: str) -> None:
    def judge(a: str, b: str) -> str:
        return reply if a == unreadable_when_first else _verdict("tie")

    with pytest.raises(ValueError):  # JSONDecodeError and ValidationError are both ValueErrors
        _compare(judge, "Paris", "Lyon")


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
    detector = _example("Regression Detection")["RegressionDetector"](
        baseline, threshold=0.05, lower_is_better={"toxicity"}
    )

    result = detector.check_for_regression(current)

    assert [r.metric for r in result["regressions"]] == failed
    assert result["has_regression"] is bool(failed)
