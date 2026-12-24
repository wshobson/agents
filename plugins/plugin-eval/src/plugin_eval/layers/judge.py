"""Layer 2: LLM Judge — semantic evaluation via Claude, model-tiered, async."""

from __future__ import annotations

import asyncio
import hashlib
import json
import math
import re
from dataclasses import dataclass
from itertools import combinations
from pathlib import Path
from typing import Any

from plugin_eval.layers._sdk import collect_sdk_output, isolated_options, usage_total_tokens
from plugin_eval.models import LayerResult
from plugin_eval.parser import ParsedSkill, parse_skill

# ---------------------------------------------------------------------------
# Anchored rubrics
# ---------------------------------------------------------------------------

ORCHESTRATION_RUBRIC = """
Score 0.0 — Poor: Skill acts as standalone agent; manages its own tool calls and sub-tasks.
Score 0.25 — Below average: Skill has some orchestration logic mixed with worker tasks.
Score 0.5 — Average: Skill delegates some tasks but still coordinates multi-step flows itself.
Score 0.75 — Good: Skill is mostly a worker; inputs/outputs documented, minimal coordination.
Score 1.0 — Excellent: Pure worker role; composable, clear contracts, no orchestration logic.
""".strip()

SCOPE_RUBRIC = """
Score 0.0 — Too thin: Stub or trivial wrapper with near-zero unique value.
Score 0.25 — Under-scoped: Covers only a narrow slice; misses obvious related tasks.
Score 0.5 — Average: Reasonable scope but either too broad or somewhat narrow.
Score 0.75 — Well-scoped: Covers one coherent domain; neither bloated nor sparse.
Score 1.0 — Perfectly calibrated: Minimal surface area, maximum cohesion, ideal composability.
""".strip()

# ---------------------------------------------------------------------------
# Model resolution
# ---------------------------------------------------------------------------

_MODEL_MAP: dict[str, str] = {
    "haiku": "claude-haiku-5-5",
    "sonnet": "claude-sonnet-5-6",
    "opus": "claude-opus-5-6",
}


def _resolve_model(tier: str) -> str:
    """Map a tier name to a full model ID."""
    return _MODEL_MAP.get(tier, _MODEL_MAP["sonnet"])


# ---------------------------------------------------------------------------
# LLM query helper (abstracted for testability)
# ---------------------------------------------------------------------------


def _extract_and_parse(messages: list) -> dict:
    """Pull assistant text from SDK messages and parse JSON.

    Returns the parsed dict on success, or an {"unmeasured": True, ...} marker
    when the run errored, produced no text, or returned non-JSON.
    """
    output = collect_sdk_output(messages)
    text = output.text.strip()
    raw = text or (output.result or "")
    if output.errored:
        return {
            "unmeasured": True,
            "error": "judge LLM call returned an error result",
            **({"raw": raw} if raw else {}),
        }
    if not raw.strip():
        return {"unmeasured": True, "error": "judge LLM returned no text"}

    stripped = raw.strip()
    fence_match = re.search(r"```(?:json)?\s*([\s\S]+?)\s*```", stripped)
    if fence_match:
        stripped = fence_match.group(1).strip()
    try:
        return json.loads(stripped)
    except json.JSONDecodeError:
        return {"unmeasured": True, "error": "judge response was not valid JSON", "raw": raw}


async def query_llm(
    prompt: str,
    system: str = "",
    model: str = "claude-sonnet-5-6",
    usage_sink: dict[str, int] | None = None,
) -> dict:
    """Call Claude via the Agent SDK and return a parsed JSON dict.

    Degrades to an {"unmeasured": True, ...} marker (never raises) when the SDK
    is missing or the call fails, so the judge layer can be skipped instead of
    crashing the whole evaluation.

    When `usage_sink` is given, the call's token usage (if any) is added to it
    under the SDK-reported model (falling back to the requested `model` if the
    stream reported none), letting callers accumulate per-model usage across
    calls even when routing or fallback selects a different model.
    """
    try:
        from claude_agent_sdk import query  # type: ignore[import-untyped]
    except ImportError:
        return {
            "unmeasured": True,
            "error": "claude-agent-sdk not installed (uv sync --extra llm)",
        }

    full_prompt = f"{system}\n\n{prompt}" if system else prompt
    try:
        messages = [
            message
            async for message in query(
                prompt=full_prompt,
                options=isolated_options(model),
            )
        ]
    except Exception as exc:  # noqa: BLE001 — judge is best-effort; degrade to unmeasured
        return {"unmeasured": True, "error": f"judge LLM call failed: {exc}"}

    if usage_sink is not None:
        output = collect_sdk_output(messages)
        tokens = usage_total_tokens(output.usage)
        if tokens:
            usage_model = output.model or model
            usage_sink[usage_model] = usage_sink.get(usage_model, 0) + tokens

    return _extract_and_parse(messages)


# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------


def _measured_score(result: Any, key: str) -> float | None:
    """Return the numeric score for an assessment, or None if it was unmeasured.

    Tolerates non-dict JSON (e.g. a list or bare string) by treating it as
    unmeasured rather than raising.
    """
    if not isinstance(result, dict) or result.get("unmeasured"):
        return None
    val = result.get(key)
    return float(val) if isinstance(val, (int, float)) else None


def _predictions_f1(reply: Any) -> float | None:
    """F1 of the triggering predictions, or None if they can't be scored."""
    predictions = reply.get("predictions") if isinstance(reply, dict) else None
    if not isinstance(predictions, list):
        return None
    pairs = []
    for p in predictions:
        if not isinstance(p, dict):
            return None
        should, would = p.get("should_trigger"), p.get("would_trigger")
        if not isinstance(should, bool) or not isinstance(would, bool):
            return None
        pairs.append((should, would))
    if not any(should for should, _ in pairs):
        return None
    hits = sum(should and would for should, would in pairs)
    misses = sum(should != would for should, would in pairs)
    return 2 * hits / (2 * hits + misses)


# Dimension -> (assessment it comes from, key that holds the score in the reply)
_DIMENSION_SOURCES: dict[str, tuple[str, str]] = {
    "triggering_accuracy": ("triggering", "f1"),
    "orchestration_fitness": ("orchestration", "score"),
    "output_quality": ("output_quality", "score"),
    "scope_calibration": ("scope", "score"),
}

JUDGE_DIMENSIONS = tuple(_DIMENSION_SOURCES)

# Model calls one judge makes: one per assessment.
CALLS_PER_JUDGE = len(_DIMENSION_SOURCES)

# Distance between neighbouring anchors in the five-point rubrics above.
RUBRIC_STEP = 0.25


def _panel_score(result: Any, key: str) -> float | None:
    """Like _measured_score, but also rejects values that cannot be a 0-1 score.

    Without this, one judge's NaN, boolean, or out-of-range value would be
    averaged into the other judges' scores.
    """
    try:
        score = _measured_score(result, key)
    except OverflowError:  # an integer too large for a float
        return None
    if score is None or isinstance(result[key], bool):
        return None
    # NaN fails the range check too.
    return score if 0.0 <= score <= 1.0 else None


def summarize_dimension(scores: list[float | None]) -> dict[str, Any]:
    """Combine one dimension's scores, one entry per judge (None = no usable score).

    The mean covers only the judges that answered. `spread` (highest minus
    lowest) and `pairs_within_step` (share of judge pairs at most one rubric
    step apart) need two answers, so they are None below that.
    """
    answered = [s for s in scores if s is not None]
    gaps = [abs(a - b) for a, b in combinations(answered, 2)]
    return {
        "scores": scores,
        "answered": len(answered),
        "mean": math.fsum(answered) / len(answered) if answered else None,
        "spread": max(gaps) if gaps else None,
        # The small allowance keeps float rounding from splitting an exact step.
        "pairs_within_step": (
            sum(gap <= RUBRIC_STEP + 1e-9 for gap in gaps) / len(gaps) if gaps else None
        ),
    }


@dataclass
class JudgeConfig:
    judges: int = 1
    concurrency: int = 4
    # Read a single judge's reply as strictly as a panel's. `score --calibration` needs
    # this, because `calibrate` counts a reply like `true` or 5 as No Answer.
    strict: bool = False

    def __post_init__(self) -> None:
        if self.judges < 1:
            raise ValueError(f"judges must be at least 1, got {self.judges}")


# ---------------------------------------------------------------------------
# Analyzer
# ---------------------------------------------------------------------------


class JudgeAnalyzer:
    """Semantic skill evaluation using Claude as a judge."""

    def __init__(self, config: JudgeConfig) -> None:
        self.config = config
        self._sem = asyncio.Semaphore(config.concurrency)

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    async def analyze_skill(self, skill_or_dir: Path | ParsedSkill) -> LayerResult:
        """Run the 4 assessments once per judge, concurrently, and return a LayerResult.

        With one judge, metadata holds that judge's four replies. With more,
        each dimension's sub-score is the mean of the judges that answered, and
        metadata["judges"] holds every reply, the answer counts, and the spread.
        """
        skill = skill_or_dir if isinstance(skill_or_dir, ParsedSkill) else parse_skill(skill_or_dir)
        # Local to this call so concurrent/repeated analyze_skill invocations on
        # the same analyzer instance never mix or accumulate token counts.
        model_usage: dict[str, int] = {}
        replies, dimensions = await self.ask_panel(skill, model_usage)

        raw_scores: dict[str, float | None]
        judge_metadata: dict[str, Any]
        if len(replies) == 1 and not self.config.strict:
            raw_scores = {
                dim: _measured_score(replies[0][source], key)
                for dim, (source, key) in _DIMENSION_SOURCES.items()
            }
        else:
            raw_scores = {dim: summary["mean"] for dim, summary in dimensions.items()}
        if len(replies) == 1:
            judge_metadata = replies[0]
        else:
            judge_metadata = {
                "judges": {
                    "requested": len(replies),
                    "dimensions": dimensions,
                    "replies": replies,
                }
            }
        sub_scores: dict[str, float] = {k: v for k, v in raw_scores.items() if v is not None}
        unmeasured = sorted(k for k, v in raw_scores.items() if v is None)

        # Layer score is display-only; the composite engine blends per-dimension
        # sub_scores (omitted keys are excluded). Use the mean of measured dims.
        score = sum(sub_scores.values()) / len(sub_scores) if sub_scores else 0.0

        metadata: dict = {
            **judge_metadata,
            "unmeasured": unmeasured,
            "model_usage": model_usage,
        }

        return LayerResult(
            layer="judge",
            score=score,
            sub_scores=sub_scores,
            metadata=metadata,
        )

    async def ask_panel(
        self, skill: ParsedSkill, usage_sink: dict[str, int]
    ) -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]]]:
        """Run every judge on a skill; return their replies and a summary per dimension."""
        replies = await asyncio.gather(
            *(self._ask_judge(skill, usage_sink) for _ in range(self.config.judges))
        )
        dimensions = {
            dim: summarize_dimension([_panel_score(reply[source], key) for reply in replies])
            for dim, (source, key) in _DIMENSION_SOURCES.items()
        }
        return replies, dimensions

    async def _query(
        self, prompt: str, system: str, model: str, usage_sink: dict[str, int] | None
    ) -> dict:
        async with self._sem:
            return await query_llm(prompt, system=system, model=model, usage_sink=usage_sink)

    async def _ask_judge(self, skill: ParsedSkill, usage_sink: dict[str, int]) -> dict[str, Any]:
        """One judge: the 4 assessments, run concurrently."""
        triggering, orchestration, output_quality, scope = await asyncio.gather(
            self.assess_triggering(skill, usage_sink),
            self.assess_orchestration(skill, usage_sink),
            self.assess_output_quality(skill, usage_sink),
            self.assess_scope(skill, usage_sink),
        )
        return {
            "triggering": triggering,
            "orchestration": orchestration,
            "output_quality": output_quality,
            "scope": scope,
        }

    # ------------------------------------------------------------------
    # Individual assessments
    # ------------------------------------------------------------------

    async def assess_triggering(
        self, skill: Path | ParsedSkill, usage_sink: dict[str, int] | None = None
    ) -> dict:
        """Generate 10 synthetic prompts and classify triggering accuracy via Haiku."""
        if isinstance(skill, Path):
            skill = parse_skill(skill)
        model = _resolve_model("haiku")

        system = (
            "You are an expert evaluator of Claude Code skills. "
            "Respond ONLY with valid JSON — no explanation, no markdown fences."
        )
        prompt = f"""Given this skill description:

<description>
{skill.description}
</description>

Generate 10 synthetic user prompts: 5 that SHOULD trigger this skill and 5 that should NOT.
For each prompt, also predict whether a typical Claude model would trigger this skill.

Return JSON matching this schema:
{{
  "predictions": [
    {{"prompt": "...", "should_trigger": true, "would_trigger": true}},
    ...
  ]
}}"""

        reply = await self._query(prompt, system, model, usage_sink)
        f1 = _predictions_f1(reply)
        return reply if f1 is None else {**reply, "f1": f1}

    async def assess_orchestration(
        self, skill: Path | ParsedSkill, usage_sink: dict[str, int] | None = None
    ) -> dict:
        """Rate orchestration fitness using an anchored rubric via Sonnet."""
        if isinstance(skill, Path):
            skill = parse_skill(skill)
        model = _resolve_model("sonnet")

        system = (
            "You are an expert evaluator of Claude Code skills. "
            "Respond ONLY with valid JSON — no explanation, no markdown fences."
        )
        prompt = f"""Evaluate this skill's orchestration fitness.

A skill should be a pure WORKER — it should NOT orchestrate other tools or agents.
It should accept clear inputs and produce clear outputs.

Rubric:
{ORCHESTRATION_RUBRIC}

Skill content:
<skill>
{skill.raw_content[:3000]}
</skill>

Return JSON:
{{
  "score": <float 0.0-1.0 matching rubric>,
  "reasoning": "<one sentence>",
  "evidence": ["<quote or observation>", ...]
}}"""

        return await self._query(prompt, system, model, usage_sink)

    async def assess_output_quality(
        self, skill: Path | ParsedSkill, usage_sink: dict[str, int] | None = None
    ) -> dict:
        """Simulate 3 tasks and judge output quality via Sonnet."""
        if isinstance(skill, Path):
            skill = parse_skill(skill)
        model = _resolve_model("sonnet")

        system = (
            "You are an expert evaluator of Claude Code skills. "
            "Respond ONLY with valid JSON — no explanation, no markdown fences."
        )
        prompt = f"""Simulate 3 realistic tasks this skill would handle, then evaluate the
expected output quality based on the skill's instructions.

Skill content:
<skill>
{skill.raw_content[:3000]}
</skill>

Return JSON:
{{
  "score": <float 0.0-1.0>,
  "simulations": [
    {{"task": "...", "expected_output": "...", "quality_notes": "..."}}
  ]
}}"""

        return await self._query(prompt, system, model, usage_sink)

    async def assess_scope(
        self, skill: Path | ParsedSkill, usage_sink: dict[str, int] | None = None
    ) -> dict:
        """Evaluate scope calibration using an anchored rubric via Sonnet."""
        if isinstance(skill, Path):
            skill = parse_skill(skill)
        model = _resolve_model("sonnet")

        system = (
            "You are an expert evaluator of Claude Code skills. "
            "Respond ONLY with valid JSON — no explanation, no markdown fences."
        )
        prompt = f"""Evaluate this skill's scope calibration.

Rubric:
{SCOPE_RUBRIC}

Skill content:
<skill>
{skill.raw_content[:3000]}
</skill>

Return JSON:
{{
  "score": <float 0.0-1.0 matching rubric>,
  "assessment": "<one sentence>"
}}"""

        return await self._query(prompt, system, model, usage_sink)


# ---------------------------------------------------------------------------
# Fingerprint
# ---------------------------------------------------------------------------


class _RequestRecorder(JudgeAnalyzer):
    """Collects what each assessment would send, without calling a model."""

    def __init__(self) -> None:
        super().__init__(JudgeConfig())
        self.requests: list[tuple[str, str, str]] = []

    async def _query(
        self, prompt: str, system: str, model: str, usage_sink: dict[str, int] | None
    ) -> dict:
        self.requests.append((model, system, prompt))
        return {}


def judge_fingerprint() -> str:
    """Hash the models and full prompts the judge uses, filled in with a made-up skill.

    A calibration report holds for one judge only. Comparing fingerprints shows whether
    a model, rubric, prompt, or the cut-off for long skills has changed since.
    """
    skill = ParsedSkill(
        path=Path("fingerprint"),
        name="fingerprint",
        description="fingerprint description",
        line_count=1,
        h2_count=0,
        h3_count=0,
        code_block_count=0,
        code_block_languages=[],
        has_examples=False,
        has_troubleshooting=False,
        has_references=False,
        has_assets=False,
        reference_files=[],
        asset_files=[],
        total_content_lines=1,
        must_never_always_count=0,
        cross_references=[],
        # Numbered and long, so that moving the cut-off changes the prompt.
        raw_content=" ".join(str(n) for n in range(20_000)),
        frontmatter={},
    )
    recorder = _RequestRecorder()
    asyncio.run(recorder._ask_judge(skill, {}))
    payload = json.dumps([sorted(recorder.requests), _DIMENSION_SOURCES])
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()
