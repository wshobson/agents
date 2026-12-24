"""Tests for `calibrate` and `score --calibration`.

Every label here is synthetic and exists only to test the arithmetic and the checks. It is
marked human_reviewed because the code under test needs that. Judge replies are canned, so
nothing calls a model. Expected numbers are worked out by hand in the comments.
"""

import json
import os
import shutil
from pathlib import Path

import pytest
from typer.testing import CliRunner

from plugin_eval.calibration import (
    CalibrationError,
    CalibrationGate,
    CalibrationRun,
    LabelResult,
    judge_status,
    summarize,
)
from plugin_eval.cli import app
from plugin_eval.engine import EvalEngine
from plugin_eval.layers import judge as judge_module
from plugin_eval.layers import monte_carlo
from plugin_eval.layers.judge import judge_fingerprint
from plugin_eval.models import Depth, EvalConfig, LayerResult
from plugin_eval.parser import parse_skill
from plugin_eval.snapshot import skill_digest

ORCHESTRATION = "orchestration_fitness"
SCOPE = "scope_calibration"
FAILED = {"unmeasured": True, "error": "judge LLM call failed: canned"}

# Four labels each at 0, 0.5, 0.75 and 1. Always answering 0.75 agrees with the last
# three groups, 12 of 16 = 0.75, which is under the 0.806 that full agreement reaches.
SPREAD = [0.0] * 4 + [0.5] * 4 + [0.75] * 4 + [1.0] * 4


class CannedJudge:
    """Stands in for query_llm. `orchestration` maps a skill name to one reply per judge."""

    def __init__(self, orchestration: dict[str, list]) -> None:
        self.orchestration = orchestration
        self.calls = 0

    async def __call__(self, prompt, system="", model="", usage_sink=None):
        self.calls += 1
        if usage_sink is not None:
            usage_sink[model] = usage_sink.get(model, 0) + 10
        if "Given this skill description" in prompt:
            return {"f1": 0.9}
        if "orchestration fitness" in prompt:
            for name, replies in self.orchestration.items():
                if f"name: {name}\n" in prompt:
                    value = replies.pop(0)
                    return value if isinstance(value, dict) else {"score": value}
        return {"score": 0.75}


@pytest.fixture(autouse=True)
def no_real_model(monkeypatch):
    async def refuse(*args, **kwargs):
        raise AssertionError("a test tried to call a real model")

    monkeypatch.setattr("plugin_eval.layers.judge.query_llm", refuse)


@pytest.fixture
def canned(monkeypatch):
    def install(scores: list) -> CannedJudge:
        """One entry per skill: a reply, or a list with one reply per judge."""
        judge = CannedJudge(
            {f"s{i:02}": s if isinstance(s, list) else [s] for i, s in enumerate(scores)}
        )
        monkeypatch.setattr("plugin_eval.layers.judge.query_llm", judge)
        return judge

    return install


class Workspace:
    """Skills s00, s01, ... and a label file next to them."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.labels_path = root / "labels.json"
        self.report_path = root / "report.json"

    def skill(self, index: int) -> Path:
        path = self.root / f"s{index:02}"
        if not path.exists():
            path.mkdir()
            (path / "SKILL.md").write_text(
                f'---\nname: s{index:02}\ndescription: "Use when testing."\n---\n\n# Skill\n'
            )
        return path

    def label(self, index: int, score: float, **changes) -> dict:
        label = {
            "skill": f"s{index:02}",
            "dimension": ORCHESTRATION,
            "score": score,
            "human_reviewed": True,
            "reviewer": "synthetic reviewer",
            "skill_digest": skill_digest(self.skill(index)),
        }
        return {k: v for k, v in (label | changes).items() if v is not None}

    def calibrate(self, labels: list[dict], *args: str):
        self.labels_path.write_text(json.dumps({"labels": labels}))
        command = ["calibrate", str(self.labels_path), "--report", str(self.report_path)]
        return CliRunner().invoke(app, [*command, *args])

    def spread_report(self, *args: str) -> dict:
        result = self.calibrate([self.label(i, s) for i, s in enumerate(SPREAD)], *args)
        assert result.exit_code == 0, result.output
        return self.report()

    def report(self) -> dict:
        return json.loads(self.report_path.read_text())

    def score(self, *args: str):
        command = ["score", str(self.skill(0)), "--calibration", str(self.report_path)]
        return CliRunner().invoke(app, [*command, *args])


@pytest.fixture
def ws(tmp_path: Path) -> Workspace:
    return Workspace(tmp_path)


def rows(pairs: list[tuple[float, float | None]], dimension: str = ORCHESTRATION):
    return [
        LabelResult(
            skill=f"s{i}",
            skill_digest=f"d{i}",
            dimension=dimension,
            human=human,
            judge=judge,
            judges_answered=int(judge is not None),
        )
        for i, (human, judge) in enumerate(pairs)
    ]


def check(pairs: list[tuple[float, float | None]], floor: float = 0.8):
    agreement = summarize(rows(pairs))[ORCHESTRATION]
    return agreement, *judge_status(agreement, floor)


class TestStatus:
    def test_sixteen_of_sixteen_clears_the_default_floor(self):
        agreement, status, _ = check([(s, s) for s in SPREAD])
        # All agree, so the bound is n / (n + 1.96^2) = 16 / 19.8416 = 0.80638...
        assert agreement.lower == pytest.approx(0.806387, abs=1e-6)
        assert agreement.upper == pytest.approx(1.0)
        assert (agreement.fixed_score, agreement.fixed_score_agreed) == (0.75, 12)
        assert status == "calibrated"

    def test_fifteen_labels_can_never_clear_it(self):
        _, status, reason = check([(s, s) for s in SPREAD[1:]])
        # 15 / 18.8416 = 0.79611
        assert status == "unknown"
        assert "too few labels" in reason
        assert "0.796" in reason

    def test_disagreements_lower_the_bound(self):
        # 18 of 20. Centre (0.9 + 3.8416/40) / 1.19208 = 0.835548, margin
        # 1.96 / 1.19208 * sqrt(0.0045 + 3.8416/1600) = 0.136586.
        agreement, status, reason = check([(s, s) for s in [*SPREAD, 0.0, 1.0]] + [(0, 1), (1, 0)])
        assert (agreement.agreed, agreement.too_high, agreement.too_low) == (18, 1, 1)
        assert agreement.lower == pytest.approx(0.69896, abs=1e-5)
        assert status == "uncalibrated"
        # The raw share, 0.9, is above the floor. The bound is what counts.
        assert "agreed with 18 of 20" in reason
        assert "under the floor of 0.8" in reason

    def test_judge_that_always_answers_the_same_on_one_sided_labels(self):
        # 16 of 16 again, but any judge stuck at a high score would do as well.
        agreement, status, reason = check([(1.0, 1.0)] * 16)
        assert agreement.lower > 0.8
        assert status == "unknown"
        assert "too alike" in reason
        assert "16 of 16" in reason

    def test_best_fixed_score_can_lie_between_the_labels(self):
        # 0.5 is one step from both groups, though nobody gave a 0.5.
        pairs = [(0.25, 0.25)] * 8 + [(0.75, 0.75)] * 8
        agreement, status, _ = check(pairs)
        assert (agreement.fixed_score, agreement.fixed_score_agreed) == (0.5, 16)
        assert status == "unknown"

    def test_same_judge_on_spread_labels(self):
        agreement, status, _ = check([(s, 0.75) for s in SPREAD])
        # It agrees with 0.5, 0.75 and 1, and is too high on all four zeros.
        assert (agreement.agreed, agreement.too_high, agreement.too_low) == (12, 4, 0)
        assert status == "uncalibrated"

    def test_clearing_the_floor_is_not_enough_if_a_fixed_score_does_better(self):
        # 85 labels at 1 and 15 at 0. The judge gets every 1 and only three of the zeros:
        # 88 of 100, lower bound 0.86594 - 0.06406 = 0.80188. Always answering 1 gets 85.
        pairs = [(1.0, 1.0)] * 85 + [(0.0, 0.0)] * 3 + [(0.0, 1.0)] * 12
        agreement, status, reason = check(pairs)
        assert agreement.lower == pytest.approx(0.80188, abs=1e-5)
        assert agreement.too_high == 12
        assert status == "uncalibrated"
        assert "would agree with 85" in reason
        # With the same labels, a judge that is always right does clear both.
        assert check([(h, h) for h, _ in pairs])[1] == "calibrated"

    def test_a_missing_answer_is_not_agreement_and_stays_in_the_total(self):
        agreement, status, _ = check([(s, s) for s in SPREAD] + [(0.5, None)])
        assert (agreement.labels, agreement.agreed, agreement.unanswered) == (17, 16, 1)
        assert (agreement.too_high, agreement.too_low) == (0, 0)
        # 16 of 17 is under the floor. Dropping the missing answer would give 0.806.
        assert status == "uncalibrated"

    def test_agreement_reaches_exactly_one_rubric_step(self):
        # 0.55 - 0.3 is 0.25000000000000006 in floating point.
        assert check([(0.3, 0.55)])[0].agreed == 1
        assert check([(0.3, 0.56)])[0].too_high == 1
        assert check([(0.56, 0.3)])[0].too_low == 1

    def test_fixed_score_gets_the_same_rounding_allowance_as_the_judge(self):
        # The labels are 0.5000000015 apart, so 0.25000000075 is within 0.25 + 1e-9 of
        # both and agrees with all 16. Exactly 0.25 or 0.75 agrees with only eight.
        humans = [0.0] * 8 + [0.5000000015] * 8
        agreement, status, _ = check([(h, 0.25000000075) for h in humans])
        assert agreement.agreed == 16
        assert agreement.fixed_score_agreed == 16
        assert agreement.fixed_score == pytest.approx(0.25, abs=2e-9)
        assert status == "unknown"
        # 0.45 agrees with both of these, but 0.199999999 + 0.250000001 rounds to just
        # above what agrees with the lower one.
        assert check([(0.199999999, 0.45), (0.7, 0.45)])[0].fixed_score_agreed == 2
        # 0.500000003 apart is too far for any single score.
        assert check([(0.0, 0.0), (0.500000003, 0.5)])[0].fixed_score_agreed == 1

    def test_fixed_score_stays_an_exact_step_when_the_allowance_gains_nothing(self):
        assert check([(s, s) for s in SPREAD])[0].fixed_score == 0.75

    def test_no_labels_is_unknown(self):
        assert judge_status(None, 0.0) == ("unknown", "no counted human labels")


class TestCalibrate:
    def test_writes_the_report(self, ws, canned):
        judge = canned([*SPREAD[:14], 0.5, 0.0])  # the last two labels are 1
        labels = [ws.label(i, s) for i, s in enumerate(SPREAD)]
        result = ws.calibrate(labels)

        assert result.exit_code == 0, result.output
        assert judge.calls == 64  # 16 skills x 4
        assert "16 skill(s) x 1 judge(s) make 64 judge model calls" in result.stderr
        # 14 of 16: centre (0.875 + 0.12005) / 1.2401 = 0.802395, margin
        # 1.96 / 1.2401 * sqrt(0.109375/16 + 3.8416/1024) = 0.162599.
        assert (
            "| Orchestration Fitness | 16 | 14 | 0 | 2 | 0 | 0.640 | 0.75 (12 of 16) "
            "| uncalibrated |" in result.stdout.splitlines()
        )
        assert "| Scope Calibration | 0 | — | — | — | — | — | — | unknown |" in result.stdout
        report = ws.report()
        assert list(report["dimensions"]) == [ORCHESTRATION]
        assert report["judge_fingerprint"] == judge_fingerprint()
        assert report["model_usage"] == {"claude-haiku-4-5-20251001": 160, "claude-sonnet-5": 480}
        assert report["results"][15]["human"] == 1.0
        assert report["results"][15]["judge"] == 0.0

    @pytest.mark.parametrize(
        ("changes", "reason"),
        [
            ({"human_reviewed": None}, "not marked human_reviewed"),
            ({"human_reviewed": False}, "not marked human_reviewed"),
            ({"reviewer": None}, "no reviewer named"),
            ({"reviewer": "  "}, "no reviewer named"),
            ({"skill_digest": None}, "no skill_digest; the skill is now "),
            ({"skill_digest": "0" * 64}, "the skill changed after it was labelled"),
            ({"skill": "missing"}, "no SKILL.md at this path"),
        ],
    )
    def test_label_that_does_not_count_is_listed(self, ws, canned, changes, reason):
        judge = canned([0.5, 0.5])
        result = ws.calibrate([ws.label(0, 0.5), ws.label(1, 0.5, **changes)])
        assert result.exit_code == 0, result.output
        assert judge.calls == 4  # the excluded skill isn't put to the judge
        [excluded] = ws.report()["excluded"]
        assert excluded["reason"].startswith(reason)
        assert reason in result.stdout
        assert ws.report()["dimensions"][ORCHESTRATION]["labels"] == 1

    def test_no_label_counts(self, ws):
        result = ws.calibrate([ws.label(0, 0.5, human_reviewed=False)])
        assert result.exit_code == 2
        assert "not marked human_reviewed" in result.stderr
        assert not ws.report_path.exists()

    def test_empty_label_file(self, ws):
        result = ws.calibrate([])
        assert result.exit_code == 2
        assert "no label in" in result.stderr

    def test_repeated_labels_count_once(self, ws, canned):
        """Copies of a row, another path, or a copied skill can't add up to 16 labels."""
        judge = canned([0.5])
        first = ws.label(0, 0.5)
        shutil.copytree(ws.root / "s00", ws.root / "copy")
        labels = [first] * 14 + [first | {"skill": "./s00/../s00"}, first | {"skill": "copy"}]
        result = ws.calibrate(labels)
        assert result.exit_code == 0, result.output
        assert judge.calls == 4
        assert ws.report()["dimensions"][ORCHESTRATION]["labels"] == 1
        assert len(ws.report()["excluded"]) == 15

    def test_conflicting_labels_are_left_out(self, ws, canned):
        canned([0.5, 0.5])
        labels = [
            ws.label(0, 0.5),
            ws.label(1, 0.25),
            ws.label(1, 1.0),
            # Only reviewed labels can conflict, so this draft doesn't affect s00.
            ws.label(0, 1.0, human_reviewed=False),
        ]
        ws.calibrate(labels)
        report = ws.report()
        assert [r["skill"] for r in report["results"]] == ["s00"]
        reasons = [e["reason"] for e in report["excluded"]]
        assert reasons.count("reviewers gave different scores (0.25, 1)") == 2

    @pytest.mark.parametrize(
        "changes",
        [
            {"dimension": "token_efficiency"},
            {"score": 1.2},
            {"score": True},
            {"score": "0.5"},
            {"score": float("nan")},
            {"human_reviewed": "yes"},
            {"human_reviwed": True},
        ],
    )
    def test_malformed_label_is_refused(self, ws, changes):
        result = ws.calibrate([ws.label(0, 0.5) | changes])
        assert result.exit_code == 2
        assert "can't use label file" in result.stderr

    @pytest.mark.parametrize("reply", [FAILED, 1.2, -0.1, True, float("nan"), 10**400])
    def test_unusable_reply_is_no_answer(self, ws, canned, reply):
        # 1.2 and True would agree with the label of 1 if they counted as scores.
        canned([1.0, reply])
        result = ws.calibrate([ws.label(0, 1.0), ws.label(1, 1.0)])
        assert result.exit_code == 0, result.output
        agreement = ws.report()["dimensions"][ORCHESTRATION]
        assert (agreement["labels"], agreement["agreed"], agreement["unanswered"]) == (2, 1, 1)

    def test_no_answer_at_all_writes_no_report(self, ws, canned):
        canned([FAILED, FAILED])
        result = ws.calibrate([ws.label(0, 1.0), ws.label(1, 1.0)])
        assert result.exit_code == 1
        assert "no usable score" in result.stderr
        assert not ws.report_path.exists()

    def test_several_judges_are_averaged_as_score_does(self, ws, canned):
        judge = canned([[0.0, 1.0], [0.25, FAILED]])
        result = ws.calibrate([ws.label(0, 0.5), ws.label(1, 0.25)], "--judges", "2")
        assert result.exit_code == 0, result.output
        assert judge.calls == 16
        assert [(r["judge"], r["judges_answered"]) for r in ws.report()["results"]] == [
            (0.5, 2),
            (0.25, 1),
        ]
        assert "for 1 label(s) some judges gave no usable score" in result.stderr

    def test_unusable_report_path_is_refused_before_any_call(self, ws):
        label = ws.label(0, 0.5)
        ws.report_path = ws.labels_path
        result = ws.calibrate([label])
        assert result.exit_code == 2
        assert json.loads(ws.labels_path.read_text()) == {"labels": [label]}
        ws.report_path = ws.root / "missing" / "report.json"
        assert ws.calibrate([label]).exit_code == 2

    @pytest.mark.parametrize("alias", ["hard link", "symlink", "other case"])
    def test_report_that_is_the_label_file_is_refused(self, ws, canned, alias):
        judge = canned([0.5])
        label = ws.label(0, 0.5)
        ws.labels_path.touch()
        if alias == "hard link":
            os.link(ws.labels_path, ws.report_path)
        elif alias == "symlink":
            ws.report_path.symlink_to(ws.labels_path)
        else:
            ws.report_path = ws.root / "LABELS.json"
            if not ws.report_path.exists():
                pytest.skip("this file system tells upper and lower case apart")
        result = ws.calibrate([label])
        assert json.loads(ws.labels_path.read_text()) == {"labels": [label]}
        assert result.exit_code == 2
        assert "would overwrite the label file" in result.stderr
        assert judge.calls == 0

    @pytest.mark.parametrize("target", ["missing/report.json", "report.json"])
    def test_symlink_to_nowhere_is_refused_before_any_call(self, ws, canned, target):
        judge = canned([0.5])
        ws.report_path = ws.root / "link.json"
        ws.report_path.symlink_to(ws.root / target)
        result = ws.calibrate([ws.label(0, 0.5)])
        if target == "report.json":  # its directory exists, so the report can be made there
            assert result.exit_code == 0, result.output
            assert ws.report_path.is_symlink()
            assert (ws.root / target).is_file()
        else:
            assert result.exit_code == 2
            assert "can't write a report" in result.stderr
            assert judge.calls == 0

    def test_symlink_loop_is_refused(self, ws):
        ws.report_path.symlink_to(ws.report_path)
        assert ws.calibrate([ws.label(0, 0.5)]).exit_code == 2

    def test_existing_report_is_replaced(self, ws, canned):
        canned([0.5])
        ws.report_path.write_text("old")
        ws.report_path.chmod(0o640)
        assert ws.calibrate([ws.label(0, 0.5)]).exit_code == 0
        assert ws.report()["dimensions"][ORCHESTRATION]["agreed"] == 1
        assert ws.report_path.stat().st_mode & 0o777 == 0o640

    def test_interrupted_write_keeps_the_old_report(self, ws, canned, monkeypatch):
        canned([0.5])
        labels = [ws.label(0, 0.5)]
        ws.report_path.write_text("old")

        def stop(*args):
            raise OSError("disk full")

        monkeypatch.setattr("plugin_eval.cli.shutil.copymode", stop)
        result = ws.calibrate(labels)
        assert result.exit_code == 1
        assert "can't write the report" in result.stderr
        assert "disk full" in result.stderr
        assert "Orchestration Fitness" in result.stdout  # the paid result is still shown
        assert ws.report_path.read_text() == "old"
        assert {p.name for p in ws.root.iterdir()} == {"labels.json", "report.json", "s00"}

    def test_draft_gets_its_permissions_before_the_text(self, ws, canned, monkeypatch):
        canned([0.5])
        labels = [ws.label(0, 0.5)]
        ws.report_path.write_text("old")
        ws.report_path.chmod(0o600)
        sizes = []
        copymode = shutil.copymode

        def spy(source, draft):
            sizes.append(draft.stat().st_size)
            copymode(source, draft)

        monkeypatch.setattr("plugin_eval.cli.shutil.copymode", spy)
        assert ws.calibrate(labels).exit_code == 0
        assert sizes == [0]
        assert ws.report_path.stat().st_mode & 0o777 == 0o600

    def test_planted_draft_is_not_followed(self, ws, canned, monkeypatch):
        canned([0.5])
        labels = [ws.label(0, 0.5)]
        victim = ws.root / "victim.txt"
        victim.write_text("keep")
        monkeypatch.setattr("plugin_eval.cli.secrets.token_hex", lambda n: "guess")
        planted = ws.root / ".report.json.guess.tmp"
        planted.symlink_to(victim)
        assert ws.calibrate(labels).exit_code != 0
        assert victim.read_text() == "keep"
        assert planted.is_symlink()  # not ours, so not removed
        assert not ws.report_path.exists()

    def test_symlink_changed_during_the_calls_has_no_effect(self, ws, canned, monkeypatch):
        canned([0.5])
        labels = [ws.label(0, 0.5)]
        checked = ws.root / "checked.json"
        ws.report_path.symlink_to(checked)
        execute = CalibrationRun.execute

        def redirect_then_execute(run, *args):
            ws.report_path.unlink()
            ws.report_path.symlink_to(ws.root / "labels.json")
            return execute(run, *args)

        monkeypatch.setattr(CalibrationRun, "execute", redirect_then_execute)
        assert ws.calibrate(labels).exit_code == 0
        assert json.loads((ws.root / "labels.json").read_text())  # still the labels
        assert "judge_fingerprint" not in (ws.root / "labels.json").read_text()
        assert "judge_fingerprint" in checked.read_text()

    def test_skill_edited_during_the_checks_is_refused(self, ws, canned, monkeypatch):
        judge = canned([0.5])
        label = ws.label(0, 0.5)

        def edit_then_parse(skill_dir):
            with (skill_dir / "SKILL.md").open("a") as f:
                f.write("One more rule.\n")
            return parse_skill(skill_dir)

        monkeypatch.setattr("plugin_eval.calibration.parse_skill", edit_then_parse)
        result = ws.calibrate([label])
        assert result.exit_code == 2
        assert "changed while it was being read" in result.stderr
        assert judge.calls == 0
        assert not ws.report_path.exists()


class TestGate:
    def test_calibrated_score_counts_and_the_rest_is_left_out(self, ws, canned):
        canned(SPREAD)
        ws.spread_report()
        canned([0.25])
        gate = CalibrationGate.load(ws.report_path)
        result = EvalEngine(EvalConfig(depth=Depth.STANDARD), gate).evaluate_skill(ws.skill(0))

        static, judge = result.layers
        assert judge.sub_scores == {ORCHESTRATION: 0.25}
        # The layer keeps the judge's own mean: (0.9 + 0.25 + 0.75 + 0.75) / 4.
        assert judge.score == pytest.approx(0.6625)
        dimensions = judge.metadata["calibration"]["dimensions"]
        assert dimensions[ORCHESTRATION]["status"] == "calibrated"
        assert dimensions[SCOPE] == {
            "judge_score": 0.75,
            "status": "unknown",
            "reason": "no counted human labels",
        }
        assert result.composite is not None
        scores = {d.name: d for d in result.composite.dimensions}
        # Blend weights are static 0.10 and judge 0.70, over their sum.
        wiring = static.sub_scores["orchestration_wiring"]
        assert scores[ORCHESTRATION].score == pytest.approx((0.10 * wiring + 0.70 * 0.25) / 0.80)
        # Only the judge measures scope at this depth, so it becomes unmeasured, not 0.
        assert scores[SCOPE].grade == "—"

    def test_deep_run_falls_back_to_static_and_monte_carlo(self, ws, canned, monkeypatch):
        async def half_activated(self, skill):
            sub_scores = {"triggering": {"activation_rate": 0.5}}
            return LayerResult(layer="monte_carlo", score=0.5, sub_scores=sub_scores)

        monkeypatch.setattr(monte_carlo.MonteCarloAnalyzer, "analyze_skill", half_activated)
        canned(SPREAD)
        ws.spread_report()
        canned([0.25])
        result = ws.score("--depth", "deep", "--output", "json")
        assert result.exit_code == 0, result.output
        data = json.loads(result.stdout)
        assert [layer["layer"] for layer in data["layers"]] == ["static", "judge", "monte_carlo"]
        assert data["layers"][1]["sub_scores"] == {ORCHESTRATION: 0.25}
        scores = {d["name"]: d["score"] for d in data["composite"]["dimensions"]}
        # The judge's 0.9 has no labels behind it, so static 0.15 and Monte Carlo 0.60 remain.
        frontmatter = data["layers"][0]["sub_scores"]["frontmatter_quality"]
        assert scores["triggering_accuracy"] == pytest.approx(
            (0.15 * frontmatter + 0.60 * 0.5) / 0.75
        )

    def test_unsupported_judge_leaves_the_static_score(self, ws, canned):
        canned([0.75] * 16)  # always the same answer
        ws.spread_report()
        canned([0.75])
        result = ws.score("--output", "json")
        assert result.exit_code == 0, result.output
        gated = json.loads(result.stdout)
        quick = CliRunner().invoke(
            app, ["score", str(ws.skill(0)), "--depth", "quick", "--output", "json"]
        )
        assert gated["composite"]["score"] == json.loads(quick.stdout)["composite"]["score"]
        stderr = " ".join(result.stderr.split())
        assert "left out of the composite" in stderr
        assert "orchestration_fitness (uncalibrated)" in stderr
        assert "scope_calibration (unknown)" in stderr

    def test_markdown_shows_status_and_raw_score(self, ws, canned):
        canned(SPREAD)
        ws.spread_report()
        canned([0.25])
        lines = ws.score().stdout.splitlines()
        assert "## Judge Calibration" in lines
        assert "Only calibrated judge scores count toward the overall score (floor 0.8)." in lines
        assert (
            "| Orchestration Fitness | 0.250 | calibrated "
            "| agreed with 16 of 16 labels, lower bound 0.806 |" in lines
        )
        assert "| Scope Calibration | 0.750 | unknown | no counted human labels |" in lines

    @pytest.mark.parametrize(
        ("judged", "reply", "score", "withheld"),
        [
            # Calibrated on orchestration only: (0.9 + 0.2 + 0.75 + 0.75) / 4 = 0.65.
            (SPREAD, 0.2, 0.65, ["triggering_accuracy", "output_quality", SCOPE]),
            # Calibrated on nothing: (0.9 + 0.6 + 0.75 + 0.75) / 4 = 0.75.
            (
                [0.75] * 16,
                0.6,
                0.75,
                ["triggering_accuracy", ORCHESTRATION, "output_quality", SCOPE],
            ),
        ],
    )
    def test_withheld_scores_are_not_shown_as_a_low_layer_score(
        self, ws, canned, judged, reply, score, withheld
    ):
        canned(judged)
        ws.spread_report()
        canned([reply, reply])
        layer = json.loads(ws.score("--output", "json").stdout)["layers"][1]
        assert layer["score"] == pytest.approx(score)
        assert layer["metadata"]["calibration"]["withheld"] == withheld
        assert set(layer["sub_scores"]).isdisjoint(withheld)
        canned([reply])
        row = f"| judge | {score:.3f} ({len(withheld)} of 4 dimensions withheld) | 0 |"
        assert row in ws.score().stdout.splitlines()

    @pytest.mark.parametrize("reply", [True, 1.2, -0.1, 5, 10**400])
    def test_reply_that_calibrate_would_not_count_is_left_out(self, ws, canned, reply):
        canned(SPREAD)
        ws.spread_report()
        canned([reply])
        result = ws.score("--output", "json")
        assert result.exit_code == 0, result.output
        layer = json.loads(result.stdout)["layers"][1]
        assert layer["sub_scores"] == {}
        assert layer["score"] == pytest.approx(0.8)  # (0.9 + 0.75 + 0.75) / 3
        assert layer["metadata"]["orchestration"] == {"score": reply}
        assert layer["metadata"]["calibration"]["dimensions"][ORCHESTRATION] == {
            "judge_score": None,
            "status": "unmeasured",
            "reason": "the judge gave no usable score",
        }
        assert "could not measure orchestration_fitness;" in " ".join(result.stderr.split())

    def test_failed_call_is_unmeasured_rather_than_withheld(self, ws, canned):
        canned(SPREAD)
        ws.spread_report()
        canned([FAILED])
        layer = json.loads(ws.score("--output", "json").stdout)["layers"][1]
        calibration = layer["metadata"]["calibration"]
        assert calibration["dimensions"][ORCHESTRATION]["judge_score"] is None
        assert calibration["dimensions"][ORCHESTRATION]["status"] == "unmeasured"
        assert calibration["withheld"] == ["triggering_accuracy", "output_quality", SCOPE]
        assert layer["metadata"]["unmeasured"] == [ORCHESTRATION]

    def test_without_the_option_a_single_reply_is_read_as_before(self, ws, canned):
        canned([True])
        result = CliRunner().invoke(app, ["score", str(ws.skill(0)), "--output", "json"])
        layer = json.loads(result.stdout)["layers"][1]
        assert layer["sub_scores"][ORCHESTRATION] == 1.0
        assert layer["score"] == pytest.approx(0.85)  # (0.9 + 1 + 0.75 + 0.75) / 4

    def test_panel_keeps_the_mean_of_its_usable_replies(self, ws, canned):
        canned([[s, s] for s in SPREAD])
        ws.spread_report("--judges", "2")
        canned([[0.2, True]])
        result = ws.score("--judges", "2", "--output", "json")
        assert result.exit_code == 0, result.output
        assert json.loads(result.stdout)["layers"][1]["sub_scores"] == {ORCHESTRATION: 0.2}

    def test_floor_is_configurable(self, ws, canned):
        canned(SPREAD)
        ws.spread_report()
        canned([0.25])
        # 16 labels can't show 0.9: the best they can give is 0.806.
        result = ws.score("--calibration-floor", "0.9")
        assert "| Orchestration Fitness | 0.250 | unknown | too few labels" in result.stdout

    def test_without_the_option_nothing_mentions_calibration(self, ws, canned):
        canned([0.25])
        result = CliRunner().invoke(app, ["score", str(ws.skill(0)), "--output", "json"])
        data = json.loads(result.stdout)
        assert "calibration" not in data["config"]
        assert "calibration" not in data["layers"][1]["metadata"]
        assert len(data["layers"][1]["sub_scores"]) == 4

    def test_report_for_another_judge_count_is_refused(self, ws, canned):
        canned([[s, s] for s in SPREAD])
        ws.spread_report("--judges", "2")
        judge = canned([0.25])
        result = ws.score()
        assert result.exit_code == 2
        assert "is for --judges 2, but this run uses --judges 1" in result.stderr
        assert judge.calls == 0

    @pytest.mark.parametrize("part", ["model", "rubric"])
    def test_report_for_another_judge_version_is_refused(self, ws, canned, monkeypatch, part):
        canned(SPREAD)
        ws.spread_report()
        if part == "model":
            monkeypatch.setitem(judge_module._MODEL_MAP, "haiku", "claude-haiku-next")
        else:
            rubric = judge_module.SCOPE_RUBRIC.replace("Too thin", "Very thin")
            monkeypatch.setattr(judge_module, "SCOPE_RUBRIC", rubric)
        judge = canned([0.25])
        result = ws.score()
        assert result.exit_code == 2
        assert "different version of the judge" in result.stderr
        assert judge.calls == 0

    def test_report_with_another_tolerance_is_refused(self, ws, canned):
        canned(SPREAD)
        ws.report_path.write_text(json.dumps(ws.spread_report() | {"tolerance": 1.0}))
        assert ws.score().exit_code == 2

    def test_edited_totals_are_refused(self, ws, canned):
        canned([0.75] * 16)
        report = ws.spread_report()
        report["dimensions"][ORCHESTRATION]["lower"] = 0.99
        ws.report_path.write_text(json.dumps(report))
        result = ws.score()
        assert result.exit_code == 2
        assert "contradicts itself" in result.stderr

    def test_repeated_results_are_refused(self, ws, canned):
        canned([0.5])
        ws.calibrate([ws.label(0, 0.5)])
        report = ws.report()
        report["results"] *= 16
        results = [LabelResult.model_validate(r) for r in report["results"]]
        report["dimensions"] = {d: a.model_dump() for d, a in summarize(results).items()}
        ws.report_path.write_text(json.dumps(report))
        assert "contradicts itself" in ws.score().stderr

    @pytest.mark.parametrize("content", [None, "", "[]", '{"labels": []}'])
    def test_other_files_are_refused(self, ws, content):
        if content is not None:
            ws.report_path.write_text(content)
        result = ws.score()
        assert result.exit_code == 2
        assert "can't use calibration report" in result.stderr

    @pytest.mark.parametrize("floor", ["-0.1", "1.1", "nan"])
    def test_floor_out_of_range_is_refused(self, ws, canned, floor):
        canned(SPREAD)
        ws.spread_report()
        result = ws.score("--calibration-floor", floor)
        assert result.exit_code == 2
        assert "must be from 0 to 1" in result.stderr

    def test_floor_without_a_report_is_refused(self, ws):
        args = ["score", str(ws.skill(0)), "--calibration-floor", "0.5"]
        result = CliRunner().invoke(app, args)
        assert result.exit_code == 2
        assert "--calibration-floor needs --calibration" in result.stderr

    def test_quick_depth_says_it_has_no_effect(self, ws, canned):
        canned(SPREAD)
        ws.spread_report()
        result = ws.score("--depth", "quick")
        assert result.exit_code == 0
        assert "--calibration has no effect here" in result.stderr

    def test_engine_checks_the_report_too(self, ws, canned):
        canned(SPREAD)
        ws.spread_report()
        gate = CalibrationGate.load(ws.report_path)
        with pytest.raises(CalibrationError, match="is for --judges 1"):
            EvalEngine(EvalConfig(judges=3), gate)


def test_fingerprint_skill_is_longer_than_the_cut_off(monkeypatch):
    """Otherwise, moving the 3,000-character cut-off wouldn't change the fingerprint."""
    prompts = []

    async def record(self, prompt, system, model, usage_sink):
        self.requests.append((model, system, prompt))
        prompts.append(prompt)
        return {}

    monkeypatch.setattr(judge_module._RequestRecorder, "_query", record)
    judge_fingerprint()
    assert len(prompts) == 4
    content = " ".join(str(n) for n in range(20_000))
    for prompt in prompts[1:]:
        assert content[:1000] in prompt
        assert content not in prompt
