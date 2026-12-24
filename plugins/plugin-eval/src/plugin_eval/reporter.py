"""Reporter — formats PluginEvalResult into JSON, Markdown, or HTML."""

from __future__ import annotations

from plugin_eval.layers.judge import RUBRIC_STEP
from plugin_eval.models import Depth, PluginEvalResult

_LAYER_TO_DEPTH: dict[frozenset[str], Depth] = {
    frozenset({"static", "judge", "monte_carlo"}): Depth.DEEP,
    frozenset({"static", "judge"}): Depth.STANDARD,
    frozenset({"static"}): Depth.QUICK,
}


def _effective_depth(result: PluginEvalResult) -> Depth:
    """Return the deepest depth actually covered by the layers that ran."""
    layer_names = frozenset(layer.layer for layer in result.layers)
    return _LAYER_TO_DEPTH.get(layer_names, Depth.QUICK)


class Reporter:
    """Converts a PluginEvalResult into various output formats."""

    # ------------------------------------------------------------------
    # JSON
    # ------------------------------------------------------------------

    def to_json(self, result: PluginEvalResult) -> str:
        """Return a pretty-printed JSON string of the full result."""
        return result.model_dump_json(indent=2)

    # ------------------------------------------------------------------
    # Markdown
    # ------------------------------------------------------------------

    def to_markdown(self, result: PluginEvalResult) -> str:
        lines: list[str] = []

        lines.append("# PluginEval Report")
        lines.append("")
        lines.append(f"**Path:** `{result.plugin_path}`")
        lines.append(f"**Timestamp:** {result.timestamp}")
        requested = Depth(result.config.depth)
        effective = _effective_depth(result)
        if effective is requested:
            lines.append(f"**Depth:** {requested.value}")
        else:
            lines.append(
                f"**Depth:** {requested.value} (requested) → {effective.value} (effective)"
            )
        lines.append("")

        if effective is not requested:
            lines.append(
                "> **Note:** Requested depth `"
                f"{requested.value}` was downgraded to `{effective.value}` "
                "because plugin-level evaluation only runs the static layer. "
                "Judge and Monte Carlo layers require per-skill evaluation — "
                "point at an individual skill directory to use the deeper "
                "layers. Composite score and confidence reflect the layers "
                "actually run."
            )
            lines.append("")

        # Overall Score
        lines.append("## Overall Score")
        lines.append("")
        if result.composite:
            c = result.composite
            score_str = f"{c.score:.1f}/100"
            badge_str = c.badge.value.replace("_", " ").title()
            lines.append("| Metric | Value |")
            lines.append("|--------|-------|")
            lines.append(f"| Score | **{score_str}** |")
            lines.append(f"| Confidence | {c.confidence_label} |")
            lines.append(f"| Badge | {badge_str} |")
            if c.ci_lower is not None and c.ci_upper is not None:
                lines.append(f"| 95% CI | [{c.ci_lower:.1f}, {c.ci_upper:.1f}] |")
            if c.anti_pattern_penalty < 1.0:
                penalty_pct = (1.0 - c.anti_pattern_penalty) * 100
                lines.append(f"| Anti-Pattern Penalty | -{penalty_pct:.0f}% |")
        else:
            lines.append("_No composite score available._")
        lines.append("")

        # Elo Rating (if present)
        if result.elo:
            elo = result.elo
            lines.append("## Elo Rating")
            lines.append("")
            lines.append("| Metric | Value |")
            lines.append("|--------|-------|")
            lines.append(f"| Rating | {elo.rating:.0f} |")
            if elo.ci_lower is not None and elo.ci_upper is not None:
                lines.append(f"| 95% CI | [{elo.ci_lower:.0f}, {elo.ci_upper:.0f}] |")
            if elo.corpus_percentile is not None:
                lines.append(f"| Corpus Percentile | {elo.corpus_percentile:.1f}% |")
            if elo.closest_comparable:
                lines.append(f"| Closest Comparable | {elo.closest_comparable} |")
            lines.append("")

        # Layer Breakdown
        lines.append("## Layer Breakdown")
        lines.append("")
        lines.append("| Layer | Score | Anti-Patterns |")
        lines.append("|-------|-------|---------------|")
        for layer in result.layers:
            ap_count = len(layer.anti_patterns)
            score = f"{layer.score:.3f}"
            withheld = (layer.metadata.get("calibration") or {}).get("withheld")
            if withheld:
                measured = len(withheld) + len(layer.sub_scores)
                score += f" ({len(withheld)} of {measured} dimensions withheld)"
            lines.append(f"| {layer.layer} | {score} | {ap_count} |")
        lines.append("")

        # Judge Agreement (only when more than one judge ran)
        judge_layer = next((lr for lr in result.layers if lr.layer == "judge"), None)
        panel = judge_layer.metadata.get("judges") if judge_layer else None
        if panel:
            lines.append("## Judge Agreement")
            lines.append("")
            lines.append(
                f"| Dimension | Judges Answered | Scores | Mean | Spread "
                f"| Pairs Within {RUBRIC_STEP} |"
            )
            lines.append(
                "|-----------|-----------------|--------|------|--------|-------------------|"
            )
            for dim, summary in panel["dimensions"].items():
                name = dim.replace("_", " ").title()
                scores = ", ".join("—" if s is None else f"{s:.2f}" for s in summary["scores"])
                mean, spread, pairs = (summary[k] for k in ("mean", "spread", "pairs_within_step"))
                lines.append(
                    f"| {name} | {summary['answered']} of {panel['requested']} | {scores} "
                    f"| {'—' if mean is None else f'{mean:.3f}'} "
                    f"| {'—' if spread is None else f'{spread:.2f}'} "
                    f"| {'—' if pairs is None else f'{pairs:.0%}'} |"
                )
            lines.append("")

        # Judge Calibration (only with a calibration report)
        calibration = judge_layer.metadata.get("calibration") if judge_layer else None
        if calibration:
            lines.append("## Judge Calibration")
            lines.append("")
            lines.append(
                "Only calibrated judge scores count toward the overall score "
                f"(floor {calibration['floor']:g})."
            )
            lines.append("")
            lines.append("| Dimension | Judge Score | Status | Why |")
            lines.append("|-----------|-------------|--------|-----|")
            for dim, check in calibration["dimensions"].items():
                name = dim.replace("_", " ").title()
                raw = check["judge_score"]
                lines.append(
                    f"| {name} | {'—' if raw is None else f'{raw:.3f}'} "
                    f"| {check['status']} | {check['reason']} |"
                )
            lines.append("")

        # Dimension Scores
        if result.composite and result.composite.dimensions:
            lines.append("## Dimension Scores")
            lines.append("")
            lines.append("| Dimension | Weight | Score | Grade |")
            lines.append("|-----------|--------|-------|-------|")
            for dim in result.composite.dimensions:
                name = dim.name.replace("_", " ").title()
                grade = dim.grade or "—"
                lines.append(f"| {name} | {dim.weight:.0%} | {dim.score:.3f} | {grade} |")
            lines.append("")

        # Elo Matchups (if present)
        if result.elo and result.elo.matches:
            lines.append("## Elo Matchups")
            lines.append("")
            lines.append("| Opponent | Elo | Result | Score |")
            lines.append("|----------|-----|--------|-------|")
            for m in result.elo.matches:
                lines.append(
                    f"| {m.opponent} | {m.opponent_elo:.0f} | {m.result} | {m.score:.3f} |"
                )
            lines.append("")

        # Anti-Patterns Detected
        all_anti_patterns = [ap for layer in result.layers for ap in layer.anti_patterns]
        lines.append("## Anti-Patterns Detected")
        lines.append("")
        if all_anti_patterns:
            lines.append("| Flag | Description | Severity |")
            lines.append("|------|-------------|----------|")
            for ap in all_anti_patterns:
                lines.append(f"| `{ap.flag}` | {ap.description} | {ap.severity:.0%} |")
        else:
            lines.append("_No anti-patterns detected._")
        lines.append("")

        # Model Usage
        lines.append("## Model Usage")
        lines.append("")
        if result.model_usage:
            lines.append("| Model | Tokens |")
            lines.append("|-------|--------|")
            for model, tokens in result.model_usage.items():
                lines.append(f"| {model} | {tokens:,} |")
        else:
            lines.append("_No model usage (static-only evaluation)._")
        lines.append("")

        return "\n".join(lines)

    # ------------------------------------------------------------------
    # HTML
    # ------------------------------------------------------------------

    def to_html(self, result: PluginEvalResult) -> str:
        """Wrap the markdown report in a dark-themed HTML page."""
        md_content = self.to_markdown(result)
        # Escape for inclusion in a <pre> block isn't ideal; use a simple
        # markdown-to-HTML approach with basic replacements.
        escaped = md_content.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

        return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>PluginEval Report</title>
  <style>
    :root {{
      --bg: #0d1117;
      --surface: #161b22;
      --border: #30363d;
      --text: #c9d1d9;
      --muted: #8b949e;
      --accent: #58a6ff;
      --green: #3fb950;
      --red: #f85149;
    }}
    * {{ box-sizing: border-box; margin: 0; padding: 0; }}
    body {{
      background: var(--bg);
      color: var(--text);
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, monospace;
      padding: 2rem;
      line-height: 1.6;
    }}
    pre {{
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 6px;
      padding: 1.5rem;
      overflow-x: auto;
      white-space: pre-wrap;
      font-size: 0.875rem;
      font-family: "SFMono-Regular", Consolas, "Liberation Mono", Menlo, monospace;
    }}
    h1 {{ color: var(--accent); margin-bottom: 1rem; font-size: 1.5rem; }}
  </style>
</head>
<body>
  <pre>{escaped}</pre>
</body>
</html>
"""
