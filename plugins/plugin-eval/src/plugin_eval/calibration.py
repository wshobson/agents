"""Check the LLM judge against human labels, and gate its scores on the result.

`calibrate` runs the judge on skills that people have scored and counts how often the
two agree. `score --calibration` reads that report and leaves out of the composite any
judge dimension that the labels don't support. Nothing here runs unless asked for.
"""

from __future__ import annotations

import asyncio
import hashlib
import math
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from plugin_eval.layers.judge import (
    _DIMENSION_SOURCES,
    JUDGE_DIMENSIONS,
    RUBRIC_STEP,
    JudgeAnalyzer,
    JudgeConfig,
    _panel_score,
    judge_fingerprint,
)
from plugin_eval.models import MAX_JUDGES, LayerResult
from plugin_eval.parser import ParsedSkill, parse_skill
from plugin_eval.snapshot import skill_digest
from plugin_eval.stats import wilson_score_ci

DEFAULT_FLOOR = 0.8

Status = Literal["calibrated", "uncalibrated", "unknown"]


class CalibrationError(ValueError):
    """The labels or the report can't be used. The message says why."""


class _Strict(BaseModel):
    # Strict types keep `"score": true` from counting as 1.0. Refusing extra keys
    # catches a misspelled field instead of falling back to its default.
    model_config = ConfigDict(strict=True, extra="forbid")


def _known_dimension(value: str) -> str:
    if value not in JUDGE_DIMENSIONS:
        raise ValueError(f"unknown judge dimension; use one of {', '.join(JUDGE_DIMENSIONS)}")
    return value


class HumanLabel(_Strict):
    skill: str  # skill directory, relative to the label file
    dimension: str
    score: float = Field(ge=0.0, le=1.0)
    human_reviewed: bool = False
    reviewer: str = ""
    skill_digest: str = ""  # version of the skill the reviewer read
    note: str = ""

    _dimension = field_validator("dimension")(_known_dimension)


class LabelFile(_Strict):
    labels: list[HumanLabel]


class LabelResult(_Strict):
    """One counted label next to the judge's score for it."""

    skill: str
    skill_digest: str
    dimension: str
    human: float = Field(ge=0.0, le=1.0)
    judge: float | None = Field(ge=0.0, le=1.0)  # None: no judge gave a usable score
    judges_answered: int = Field(ge=0, le=MAX_JUDGES)

    _dimension = field_validator("dimension")(_known_dimension)


class ExcludedLabel(_Strict):
    skill: str
    dimension: str
    reason: str


class Agreement(_Strict):
    """How the judge did on one dimension. The four counts add up to `labels`."""

    labels: int
    agreed: int
    too_high: int
    too_low: int
    unanswered: int
    lower: float  # Wilson 95% interval for agreed / labels
    upper: float
    # The single score that would agree with the most labels if the judge always gave
    # it, and how many labels that is. A judge has to beat this to show anything.
    fixed_score: float
    fixed_score_agreed: int


class CalibrationReport(_Strict):
    schema_version: Literal[1] = 1
    created: str
    labels_sha256: str
    judges: int = Field(ge=1, le=MAX_JUDGES)
    tolerance: float
    judge_fingerprint: str
    model_usage: dict[str, int]
    dimensions: dict[str, Agreement]
    results: list[LabelResult]
    excluded: list[ExcludedLabel]


# ---------------------------------------------------------------------------
# Labels
# ---------------------------------------------------------------------------


def load_labels(path: Path) -> tuple[list[HumanLabel], str]:
    """Return the labels in a file and the file's sha256."""
    try:
        data = path.read_bytes()
        return LabelFile.model_validate_json(data).labels, hashlib.sha256(data).hexdigest()
    except (OSError, ValidationError) as exc:
        raise CalibrationError(f"can't use label file {path}: {exc}") from exc


def select_labels(
    labels: list[HumanLabel], base: Path
) -> tuple[list[tuple[HumanLabel, Path]], list[ExcludedLabel]]:
    """Split labels into the ones that count and the ones that don't, with reasons.

    A label counts when a named person reviewed it and the skill hasn't changed since.
    Each skill and dimension counts once, however many rows or paths repeat it, because
    the judge is only asked about it once.
    """
    excluded: list[ExcludedLabel] = []

    def exclude(label: HumanLabel, reason: str) -> None:
        excluded.append(ExcludedLabel(skill=label.skill, dimension=label.dimension, reason=reason))

    groups: dict[tuple[str, str], list[tuple[HumanLabel, Path]]] = {}
    for label in labels:
        skill_dir = base / label.skill
        if not label.human_reviewed:
            exclude(label, "not marked human_reviewed")
        elif not label.reviewer.strip():
            exclude(label, "no reviewer named")
        elif not (skill_dir / "SKILL.md").is_file():
            exclude(label, "no SKILL.md at this path")
        elif not label.skill_digest:
            exclude(label, f"no skill_digest; the skill is now {skill_digest(skill_dir)}")
        elif label.skill_digest != skill_digest(skill_dir):
            exclude(label, "the skill changed after it was labelled")
        else:
            key = (label.skill_digest, label.dimension)
            groups.setdefault(key, []).append((label, skill_dir))

    counted: list[tuple[HumanLabel, Path]] = []
    for group in groups.values():
        scores = sorted({label.score for label, _ in group})
        if len(scores) > 1:
            listed = ", ".join(f"{s:g}" for s in scores)
            for label, _ in group:
                exclude(label, f"reviewers gave different scores ({listed})")
            continue
        counted.append(group[0])
        for label, _ in group[1:]:
            exclude(label, "repeats a label that already counts")
    return counted, excluded


# ---------------------------------------------------------------------------
# Agreement
# ---------------------------------------------------------------------------


def _agrees(judge: float, human: float) -> bool:
    # The small allowance keeps float rounding from splitting an exact step.
    return abs(judge - human) <= RUBRIC_STEP + 1e-9


def _highest_agreeing(human: float) -> float:
    """Return the highest score up to 1 that still agrees with a label."""
    # Adding the gap can round to just above or below the limit, so step down to it.
    score = math.nextafter(human + RUBRIC_STEP + 1e-9, 2.0)
    while not _agrees(score, human):
        score = math.nextafter(score, 0.0)
    return min(score, 1.0)


def _best_fixed_score(humans: list[float]) -> tuple[float, int]:
    """Return the score that agrees with the most labels if always given, and how many.

    The best one sits as far above some label as agreement allows, so trying those is
    enough. Exact steps come first, so the allowance is used only when it gains a label.
    """
    labels = sorted(set(humans), reverse=True)
    candidates = [min(human + RUBRIC_STEP, 1.0) for human in labels]
    candidates += [_highest_agreeing(human) for human in labels]
    counts = {fixed: sum(_agrees(fixed, human) for human in humans) for fixed in candidates}
    best = max(counts, key=lambda fixed: counts[fixed])  # the first of equals
    return best, counts[best]


def summarize(results: list[LabelResult]) -> dict[str, Agreement]:
    """Count agreement per dimension. Dimensions without labels are left out."""
    summary: dict[str, Agreement] = {}
    for dim in JUDGE_DIMENSIONS:
        rows = [r for r in results if r.dimension == dim]
        if not rows:
            continue
        answered = [(r.judge, r.human) for r in rows if r.judge is not None]
        agreed = sum(_agrees(judge, human) for judge, human in answered)
        too_high = sum(judge > human and not _agrees(judge, human) for judge, human in answered)
        # A missing answer stays in the total, so a judge can't pass by failing.
        lower, upper = wilson_score_ci(agreed, len(rows))
        fixed_score, fixed_agreed = _best_fixed_score([r.human for r in rows])
        summary[dim] = Agreement(
            labels=len(rows),
            agreed=agreed,
            too_high=too_high,
            too_low=len(answered) - agreed - too_high,
            unanswered=len(rows) - len(answered),
            lower=lower,
            upper=upper,
            fixed_score=fixed_score,
            fixed_score_agreed=fixed_agreed,
        )
    return summary


def judge_status(agreement: Agreement | None, floor: float) -> tuple[Status, str]:
    """Decide whether the labels support the judge on one dimension.

    The lower bound must reach the floor and beat the best fixed score. "unknown" means
    the labels couldn't have shown that even if the judge had agreed with all of them.
    """
    if agreement is None:
        return "unknown", "no counted human labels"
    a = agreement
    best_lower, _ = wilson_score_ci(a.labels, a.labels)
    fixed_rate = a.fixed_score_agreed / a.labels
    fixed = f"always answering {a.fixed_score:g} would agree with {a.fixed_score_agreed}"
    if best_lower < floor:
        return "unknown", (
            f"too few labels: agreeing with all {a.labels} gives a lower bound of "
            f"{best_lower:.3f}, under the floor of {floor:g}"
        )
    if best_lower <= fixed_rate:
        return "unknown", f"labels too alike: {fixed} of {a.labels}"
    counts = f"agreed with {a.agreed} of {a.labels} labels, lower bound {a.lower:.3f}"
    if a.lower < floor:
        return "uncalibrated", f"{counts}, under the floor of {floor:g}"
    if a.lower <= fixed_rate:
        return "uncalibrated", f"{counts}, but {fixed}"
    return "calibrated", counts


# ---------------------------------------------------------------------------
# calibrate
# ---------------------------------------------------------------------------


@dataclass
class CalibrationRun:
    """Labels that passed every check, ready to put to the judge."""

    labels_sha256: str
    counted: list[tuple[HumanLabel, Path]]
    excluded: list[ExcludedLabel]
    skills: dict[str, ParsedSkill]  # by digest

    @classmethod
    def prepare(cls, labels_path: Path) -> CalibrationRun:
        """Do every check that needs no model call, so bad labels cost nothing."""
        labels, sha256 = load_labels(labels_path)
        counted, excluded = select_labels(labels, labels_path.parent)
        if not counted:
            reasons = "".join(f"\n  {e.skill} ({e.dimension}): {e.reason}" for e in excluded)
            raise CalibrationError(f"no label in {labels_path} counts{reasons}")
        skills: dict[str, ParsedSkill] = {}
        for label, skill_dir in counted:
            if label.skill_digest not in skills:
                try:
                    skills[label.skill_digest] = parse_skill(skill_dir)
                except (OSError, ValueError) as exc:
                    raise CalibrationError(f"can't read skill {label.skill}: {exc}") from exc
        return cls(sha256, counted, excluded, skills)

    def execute(self, judges: int, concurrency: int) -> CalibrationReport:
        """Ask the judge about every skill and compare its scores with the labels."""
        usage: dict[str, int] = {}

        async def ask_all() -> list[dict]:
            analyzer = JudgeAnalyzer(JudgeConfig(judges=judges, concurrency=concurrency))
            panels = await asyncio.gather(
                *(analyzer.ask_panel(skill, usage) for skill in self.skills.values())
            )
            return [dimensions for _, dimensions in panels]

        answers = dict(zip(self.skills, asyncio.run(ask_all()), strict=True))
        results = [
            LabelResult(
                skill=label.skill,
                skill_digest=label.skill_digest,
                dimension=label.dimension,
                human=label.score,
                judge=answers[label.skill_digest][label.dimension]["mean"],
                judges_answered=answers[label.skill_digest][label.dimension]["answered"],
            )
            for label, _ in self.counted
        ]
        if all(r.judge is None for r in results):
            raise CalibrationError(
                "the judge gave no usable score, so there is nothing to compare. Check that "
                "claude-agent-sdk is installed and a model is configured"
            )
        return CalibrationReport(
            created=datetime.now(UTC).isoformat(),
            labels_sha256=self.labels_sha256,
            judges=judges,
            tolerance=RUBRIC_STEP,
            judge_fingerprint=judge_fingerprint(),
            model_usage=usage,
            dimensions=summarize(results),
            results=results,
            excluded=self.excluded,
        )


def format_report(report: CalibrationReport, floor: float = DEFAULT_FLOOR) -> str:
    """Render a calibration report as Markdown."""
    lines = [
        "# Judge Calibration",
        "",
        f"| Dimension | Labels | Agreed | Too High | Too Low | No Answer | 95% Lower Bound "
        f"| Best Fixed Score | At Floor {floor:g} |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    reasons = []
    for dim in JUDGE_DIMENSIONS:
        name = dim.replace("_", " ").title()
        a = report.dimensions.get(dim)
        status, reason = judge_status(a, floor)
        reasons.append(f"- {name}: {reason}")
        if a is None:
            lines.append(f"| {name} | 0 | — | — | — | — | — | — | {status} |")
        else:
            lines.append(
                f"| {name} | {a.labels} | {a.agreed} | {a.too_high} | {a.too_low} "
                f"| {a.unanswered} | {a.lower:.3f} "
                f"| {a.fixed_score:g} ({a.fixed_score_agreed} of {a.labels}) | {status} |"
            )
    lines += ["", *reasons]
    if report.excluded:
        lines += ["", "Labels that don't count:", ""]
        lines += [f"- {e.skill} ({e.dimension}): {e.reason}" for e in report.excluded]
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# score --calibration
# ---------------------------------------------------------------------------


@dataclass
class CalibrationGate:
    """Keeps judge dimensions out of the composite unless a report supports them."""

    report: CalibrationReport
    floor: float = DEFAULT_FLOOR

    def __post_init__(self) -> None:
        if not 0.0 <= self.floor <= 1.0:  # false for NaN too
            raise CalibrationError(f"the calibration floor must be from 0 to 1, got {self.floor}")

    @classmethod
    def load(cls, path: Path, floor: float = DEFAULT_FLOOR) -> CalibrationGate:
        try:
            report = CalibrationReport.model_validate_json(path.read_bytes())
        except (OSError, ValidationError) as exc:
            raise CalibrationError(f"can't use calibration report {path}: {exc}") from exc
        pairs = {(r.skill_digest, r.dimension) for r in report.results}
        if len(pairs) != len(report.results) or report.dimensions != summarize(report.results):
            raise CalibrationError(
                f"calibration report {path} contradicts itself: its totals don't match its "
                "label results. Run `plugin-eval calibrate` again"
            )
        return cls(report, floor)

    def check_judge(self, judges: int) -> None:
        """Refuse a report about a different judge from the one about to run."""
        if self.report.judges != judges:
            raise CalibrationError(
                f"the calibration report is for --judges {self.report.judges}, "
                f"but this run uses --judges {judges}"
            )
        if (
            self.report.judge_fingerprint != judge_fingerprint()
            or self.report.tolerance != RUBRIC_STEP
        ):
            raise CalibrationError(
                "the calibration report is for a different version of the judge: its models, "
                "prompts, or tolerance have changed. Run `plugin-eval calibrate` again"
            )

    def apply(self, judge_result: LayerResult) -> LayerResult:
        """Drop unsupported sub-scores and list them as withheld.

        The layer score stays the judge's own mean, and every raw score stays in the
        metadata. Neither affects the composite, which reads only the sub-scores.
        """
        metadata = judge_result.metadata
        dimensions = {}
        for dim, (source, key) in _DIMENSION_SOURCES.items():
            status, reason = judge_status(self.report.dimensions.get(dim), self.floor)
            raw = judge_result.sub_scores.get(dim)
            # A single judge's reply is read leniently, but `calibrate` counts one like
            # `true` or 1.2 as No Answer. Several judges' replies are already checked.
            if (
                status == "calibrated"
                and raw is not None
                and "judges" not in metadata
                and _panel_score(metadata[source], key) is None
            ):
                status, reason = "no answer", "the judge's reply isn't a score from 0 to 1"
            dimensions[dim] = {"judge_score": raw, "status": status, "reason": reason}
        kept = {
            dim: score
            for dim, score in judge_result.sub_scores.items()
            if dimensions[dim]["status"] == "calibrated"
        }
        return judge_result.model_copy(
            update={
                "sub_scores": kept,
                "metadata": {
                    **metadata,
                    "calibration": {
                        "floor": self.floor,
                        "report_created": self.report.created,
                        "labels_sha256": self.report.labels_sha256,
                        "withheld": [d for d in judge_result.sub_scores if d not in kept],
                        "dimensions": dimensions,
                    },
                },
            }
        )
