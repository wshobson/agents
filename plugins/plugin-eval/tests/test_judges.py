"""Tests for `--judges N`. Every judge reply is canned, so nothing here calls a model.

Expected means, spreads, and pair shares are worked out by hand in the comments.
"""

import asyncio
import json
import math
import re
from pathlib import Path

import pytest
from typer.testing import CliRunner

from plugin_eval.cli import app
from plugin_eval.engine import EvalEngine
from plugin_eval.layers import monte_carlo
from plugin_eval.layers.judge import JudgeAnalyzer, JudgeConfig, summarize_dimension
from plugin_eval.models import Depth, EvalConfig, LayerResult

TRIGGERING = "triggering_accuracy"
ORCHESTRATION = "orchestration_fitness"
OUTPUT = "output_quality"
SCOPE = "scope_calibration"
DIMENSIONS = [TRIGGERING, ORCHESTRATION, OUTPUT, SCOPE]

# A phrase that appears only in that assessment's prompt.
PROMPT_MARKERS = {
    TRIGGERING: "Given this skill description",
    ORCHESTRATION: "Evaluate this skill's orchestration fitness",
    OUTPUT: "Simulate 3 realistic tasks",
    SCOPE: "Evaluate this skill's scope calibration",
}

FAILED = {"unmeasured": True, "error": "judge LLM call failed: canned"}


class CannedJudges:
    """Stands in for query_llm. Answers by prompt, so call order doesn't matter.

    `scores` maps a dimension to one entry per judge: a number, or a whole
    reply such as FAILED. Dimensions not listed score 0.75 for every judge.
    """

    def __init__(self, **scores: list) -> None:
        self.scores = scores
        self.calls: list[str] = []

    async def __call__(self, prompt, system="", model="", usage_sink=None):
        dim = next(d for d, marker in PROMPT_MARKERS.items() if marker in prompt)
        judge = self.calls.count(dim)
        self.calls.append(dim)
        if usage_sink is not None:
            usage_sink[model] = usage_sink.get(model, 0) + 10
        value = self.scores[dim][judge] if dim in self.scores else 0.75
        if isinstance(value, (dict, list)):
            return value
        return {"f1" if dim == TRIGGERING else "score": value}


@pytest.fixture(autouse=True)
def no_real_model(monkeypatch):
    """Fail loudly if a test reaches the model without canned replies."""

    async def refuse(*args, **kwargs):
        raise AssertionError("a test tried to call a real model")

    monkeypatch.setattr("plugin_eval.layers.judge.query_llm", refuse)


@pytest.fixture
def canned(monkeypatch):
    def install(**scores: list) -> CannedJudges:
        judges = CannedJudges(**scores)
        monkeypatch.setattr("plugin_eval.layers.judge.query_llm", judges)
        return judges

    return install


def analyze(skill_dir: Path, judges: int) -> LayerResult:
    return asyncio.run(JudgeAnalyzer(JudgeConfig(judges=judges)).analyze_skill(skill_dir))


def score_cli(skill_dir: Path, *args: str):
    return CliRunner().invoke(app, ["score", str(skill_dir), *args])


class TestDefaultUnchanged:
    """Controls: these hold on the code before `--judges` as well."""

    def test_one_judge_makes_four_calls_and_keeps_its_metadata(self, canned, sample_skill_dir):
        judges = canned(orchestration_fitness=[0.5])
        result = asyncio.run(JudgeAnalyzer(JudgeConfig()).analyze_skill(sample_skill_dir))

        assert sorted(judges.calls) == sorted(DIMENSIONS)
        # (0.75 + 0.5 + 0.75 + 0.75) / 4 = 0.6875
        assert result.score == 0.6875
        assert result.metadata == {
            "triggering": {"f1": 0.75},
            "orchestration": {"score": 0.5},
            "output_quality": {"score": 0.75},
            "scope": {"score": 0.75},
            "unmeasured": [],
            "model_usage": {"claude-haiku-4-5-20251001": 10, "claude-sonnet-5": 30},
        }

    def test_default_cli_run_prints_nothing_about_judges(self, canned, sample_skill_dir):
        judges = canned()
        result = score_cli(sample_skill_dir)
        assert result.exit_code == 0
        assert len(judges.calls) == 4
        assert "Judge Agreement" not in result.stdout
        assert "judge model calls" not in result.stderr


class TestThreeJudges:
    def test_agreeing_judges(self, canned, sample_skill_dir):
        judges = canned()
        result = analyze(sample_skill_dir, judges=3)

        # 3 judges x 4 assessments
        assert len(judges.calls) == 12
        assert [judges.calls.count(dim) for dim in DIMENSIONS] == [3, 3, 3, 3]
        assert result.sub_scores == dict.fromkeys(DIMENSIONS, 0.75)
        assert result.metadata["unmeasured"] == []
        panel = result.metadata["judges"]
        assert panel["requested"] == 3
        for dim in DIMENSIONS:
            assert panel["dimensions"][dim] == {
                "scores": [0.75, 0.75, 0.75],
                "answered": 3,
                "mean": 0.75,
                "spread": 0.0,
                "pairs_within_step": 1.0,
            }

    def test_disagreeing_judges(self, canned, sample_skill_dir):
        canned(orchestration_fitness=[0.25, 0.25, 1.0])
        result = analyze(sample_skill_dir, judges=3)

        # Mean (0.25 + 0.25 + 1.0) / 3 = 0.5, while the median would be 0.25.
        # Gaps 0, 0.75, 0.75: the largest is 0.75, and 1 of 3 pairs is within 0.25.
        assert result.sub_scores[ORCHESTRATION] == 0.5
        summary = result.metadata["judges"]["dimensions"][ORCHESTRATION]
        assert summary["answered"] == 3
        assert summary["spread"] == 0.75
        assert summary["pairs_within_step"] == pytest.approx(1 / 3)
        # (0.75 + 0.5 + 0.75 + 0.75) / 4 = 0.6875
        assert result.score == 0.6875

    def test_failed_judge_is_left_out_of_the_mean(self, canned, sample_skill_dir):
        judges = canned(output_quality=[0.5, FAILED, 1.0])
        result = analyze(sample_skill_dir, judges=3)

        # Mean of the two answers: (0.5 + 1.0) / 2 = 0.75. Counting the failure
        # as 0 would give 0.5. The one pair is 0.5 apart, so none is within 0.25.
        assert result.metadata["judges"]["dimensions"][OUTPUT] == {
            "scores": [0.5, None, 1.0],
            "answered": 2,
            "mean": 0.75,
            "spread": 0.5,
            "pairs_within_step": 0.0,
        }
        assert result.sub_scores[OUTPUT] == 0.75
        assert result.metadata["unmeasured"] == []
        # A failed call isn't retried.
        assert len(judges.calls) == 12

    def test_all_failed_is_unmeasured_not_zero(self, canned, sample_skill_dir):
        judges = canned(**{dim: [FAILED] * 3 for dim in DIMENSIONS})
        result = analyze(sample_skill_dir, judges=3)

        assert len(judges.calls) == 12
        assert result.sub_scores == {}
        assert result.metadata["unmeasured"] == sorted(DIMENSIONS)
        for summary in result.metadata["judges"]["dimensions"].values():
            assert summary == {
                "scores": [None, None, None],
                "answered": 0,
                "mean": None,
                "spread": None,
                "pairs_within_step": None,
            }

    @pytest.mark.parametrize(
        "reply",
        [
            [],
            {"reasoning": "no score key"},
            {"score": "0.9"},
            {"score": None},
            {"score": True},
            {"score": math.nan},
            {"score": 7},
            {"score": -0.5},
            {"score": 10**400},
        ],
        ids=["list", "missing", "string", "null", "boolean", "nan", "above_1", "below_0", "huge"],
    )
    def test_unusable_reply_does_not_count_as_an_answer(self, canned, sample_skill_dir, reply):
        canned(scope_calibration=[0.25, reply, 0.75])
        result = analyze(sample_skill_dir, judges=3)

        # (0.25 + 0.75) / 2 = 0.5
        assert result.sub_scores[SCOPE] == 0.5
        assert result.metadata["judges"]["dimensions"][SCOPE]["answered"] == 2

    def test_replies_and_token_usage_cover_every_judge(self, canned, sample_skill_dir):
        canned(scope_calibration=[0.25, FAILED, 0.75])
        result = analyze(sample_skill_dir, judges=3)

        replies = result.metadata["judges"]["replies"]
        assert [r["scope"] for r in replies] == [{"score": 0.25}, FAILED, {"score": 0.75}]
        # 10 tokens a call: 3 triggering calls on Haiku, 9 others on Sonnet.
        assert result.metadata["model_usage"] == {
            "claude-haiku-4-5-20251001": 30,
            "claude-sonnet-5": 90,
        }


class TestSummarizeDimension:
    def test_one_answer_has_no_spread(self):
        """One score can't show agreement, so the spread is unknown rather than 0."""
        summary = summarize_dimension([None, 0.5, None])
        assert summary["mean"] == 0.5
        assert summary["answered"] == 1
        assert summary["spread"] is None
        assert summary["pairs_within_step"] is None

    def test_a_gap_of_exactly_one_rubric_step_is_within_it(self):
        # 0.55 - 0.3 is 0.25000000000000006 in floating point.
        assert summarize_dimension([0.3, 0.55])["pairs_within_step"] == 1.0
        assert summarize_dimension([0.3, 0.56])["pairs_within_step"] == 0.0


class TestEngineAndCli:
    def test_mean_reaches_the_composite(self, canned, sample_skill_dir):
        canned(output_quality=[0.25, 0.25, 1.0])
        config = EvalConfig(depth=Depth.STANDARD, judges=3)
        result = EvalEngine(config).evaluate_skill(sample_skill_dir)
        assert result.composite is not None
        scores = {d.name: d.score for d in result.composite.dimensions}
        # Only the judge measures output_quality at standard depth, so no blending.
        assert scores[OUTPUT] == 0.5

    def test_score_reports_agreement_and_call_count(self, canned, sample_skill_dir):
        judges = canned(
            orchestration_fitness=[0.25, 0.25, 1.0], output_quality=[0.5, FAILED, FAILED]
        )
        result = score_cli(sample_skill_dir, "--judges", "3")
        assert result.exit_code == 0
        assert len(judges.calls) == 12
        assert "3 judges make 12 judge model calls" in result.stderr
        rows = result.stdout.splitlines()
        assert "| Triggering Accuracy | 3 of 3 | 0.75, 0.75, 0.75 | 0.750 | 0.00 | 100% |" in rows
        assert "| Orchestration Fitness | 3 of 3 | 0.25, 0.25, 1.00 | 0.500 | 0.75 | 33% |" in rows
        assert "| Output Quality | 1 of 3 | 0.50, —, — | 0.500 | — | — |" in rows
        # rich wraps the warning, so compare with the line breaks removed.
        stderr = " ".join(result.stderr.split())
        assert "no usable score for output_quality (1 of 3);" in stderr

    def test_json_output_carries_the_panel(self, canned, sample_skill_dir):
        canned(orchestration_fitness=[0.25, 0.25, 1.0])
        result = score_cli(sample_skill_dir, "--judges", "3", "--output", "json")
        data = json.loads(result.stdout)
        assert data["config"]["judges"] == 3
        judge = next(layer for layer in data["layers"] if layer["layer"] == "judge")
        assert judge["metadata"]["judges"]["dimensions"][ORCHESTRATION]["mean"] == 0.5

    def test_all_failed_run_warns_and_keeps_the_static_score(self, canned, sample_skill_dir):
        canned(**{dim: [FAILED] * 2 for dim in DIMENSIONS})
        result = score_cli(sample_skill_dir, "--judges", "2")
        assert result.exit_code == 0
        assert "could not measure" in result.stderr
        assert "| Scope Calibration | 0 of 2 | —, — | — | — | — |" in result.stdout

    def test_certify_passes_judges_through(self, canned, sample_skill_dir, monkeypatch):
        async def no_runs(self, skill):
            return LayerResult(layer="monte_carlo", score=0.0)

        monkeypatch.setattr(monte_carlo.MonteCarloAnalyzer, "analyze_skill", no_runs)
        judges = canned()
        result = CliRunner().invoke(app, ["certify", str(sample_skill_dir), "--judges", "2"])
        assert result.exit_code == 0
        assert len(judges.calls) == 8

    @pytest.mark.parametrize("command", ["score", "certify"])
    @pytest.mark.parametrize("value", ["0", "-1", "6"])
    def test_out_of_range_is_rejected_before_any_call(
        self, canned, sample_skill_dir, command, value
    ):
        judges = canned()
        result = CliRunner().invoke(app, [command, str(sample_skill_dir), "--judges", value])
        assert result.exit_code == 2
        # "No such option" also exits 2, so check the message too. Under GitHub Actions
        # rich colours the option name, so drop the escape codes before matching.
        stderr = re.sub(r"\x1b\[[0-9;]*m", "", result.stderr)
        assert "Invalid value for '--judges'" in stderr
        assert judges.calls == []

    @pytest.mark.parametrize("value", [0, -1])
    def test_judge_config_rejects_fewer_than_one(self, value):
        with pytest.raises(ValueError, match=f"judges must be at least 1, got {value}"):
            JudgeConfig(judges=value)

    def test_quick_depth_says_judges_has_no_effect(self, canned, sample_skill_dir):
        judges = canned()
        result = score_cli(sample_skill_dir, "--depth", "quick", "--judges", "3")
        assert result.exit_code == 0
        assert "--judges has no effect" in result.stderr
        assert judges.calls == []

    def test_plugin_target_says_judges_has_no_effect(self, canned, sample_plugin_dir):
        judges = canned()
        result = score_cli(sample_plugin_dir, "--judges", "3")
        assert result.exit_code == 0
        assert "--judges has no effect" in result.stderr
        assert judges.calls == []
