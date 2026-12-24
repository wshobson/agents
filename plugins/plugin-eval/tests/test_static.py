from pathlib import Path

import pytest

from plugin_eval.layers.static import _TRIGGER_PATTERN, StaticAnalyzer
from plugin_eval.models import LayerResult


def _make_skill(tmp_path: Path, description: str, name: str = "test-skill") -> Path:
    skill_dir = tmp_path / name
    skill_dir.mkdir()
    (skill_dir / "SKILL.md").write_text(
        f"---\nname: {name}\ndescription: \"{description}\"\n---\n\n"
        "# Skill\n\n## Overview\n\nBody.\n"
    )
    return skill_dir


class TestStaticAnalyzer:
    def test_analyze_valid_skill(self, sample_skill_dir: Path):
        analyzer = StaticAnalyzer()
        result = analyzer.analyze_skill(sample_skill_dir)
        assert isinstance(result, LayerResult)
        assert result.layer == "static"
        assert result.score > 0.5
        assert len(result.anti_patterns) == 0

    def test_analyze_poor_skill(self, poor_skill_dir: Path):
        analyzer = StaticAnalyzer()
        result = analyzer.analyze_skill(poor_skill_dir)
        assert result.score < 0.7
        flags = [ap.flag for ap in result.anti_patterns]
        assert "OVER_CONSTRAINED" in flags
        assert "MISSING_TRIGGER" in flags

    def test_analyze_plugin(self, sample_plugin_dir: Path):
        analyzer = StaticAnalyzer()
        result = analyzer.analyze_plugin(sample_plugin_dir)
        assert result.layer == "static"
        assert result.score > 0.5
        assert "skill_scores" in result.sub_scores
        assert "agent_scores" in result.sub_scores

    def test_anti_pattern_penalty(self):
        analyzer = StaticAnalyzer()
        assert analyzer._anti_pattern_penalty(0) == 1.0
        assert analyzer._anti_pattern_penalty(2) == pytest.approx(0.9)
        assert analyzer._anti_pattern_penalty(10) == 0.5
        assert analyzer._anti_pattern_penalty(20) == 0.5

    def test_description_pushiness_score(self):
        analyzer = StaticAnalyzer()
        good = "Test skill for evaluation. Use when testing plugin-eval. Use PROACTIVELY for quality checks."
        weak = "A skill."
        assert analyzer._description_pushiness(good) > analyzer._description_pushiness(weak)

    def test_nested_cross_reference_resolves_from_skill_directory(self, tmp_path: Path):
        skill_dir = _make_skill(tmp_path, "Use when testing nested references.", "parent")
        nested_skill = skill_dir / "sub-skills" / "child"
        nested_skill.mkdir(parents=True)
        (nested_skill / "SKILL.md").write_text("# Child\n")
        (skill_dir / "SKILL.md").write_text(
            (skill_dir / "SKILL.md").read_text()
            + "\nSee `sub-skills/child/SKILL.md`.\n"
        )

        result = StaticAnalyzer().analyze_skill(skill_dir)

        assert "DEAD_CROSS_REF" not in [ap.flag for ap in result.anti_patterns]


def test_only_missing_reference_files_are_flagged(tmp_path: Path):
    skill_dir = _make_skill(tmp_path, "Use when testing reference links.")
    (skill_dir / "references" / "api").mkdir(parents=True)
    (skill_dir / "references" / "guide.md").write_text("# Guide\n\n## Setup\n")
    (skill_dir / "references" / "api" / "auth.md").write_text("# Auth\n")
    (skill_dir / "references" / "lost.md").symlink_to("moved.md")
    with (skill_dir / "SKILL.md").open("a") as skill_md:
        skill_md.write(
            "\n[Setup](references/guide.md#setup)\n"
            "[Auth](references/api/auth.md)\n"
            "[Up](references/api/../guide.md)\n"
            "[Gone](references/gone.md#setup)\n"
            "[Wrong folder](references/api/guide.md)\n"
            "[Outside](references/../SKILL.md)\n"
            "[Dangling symlink](references/lost.md)\n"
        )

    result = StaticAnalyzer().analyze_skill(skill_dir)

    orphans = [p.description for p in result.anti_patterns if p.flag == "ORPHAN_REFERENCE"]
    assert [d.split("'")[1] for d in orphans] == [
        "references/gone.md#setup",
        "references/api/guide.md",
        "references/../SKILL.md",
        "references/lost.md",
    ]


def _make_skill_with_code_blocks(tmp_path: Path, blocks: int, name: str) -> Path:
    skill_dir = tmp_path / name
    skill_dir.mkdir()
    body = "\n\n".join(["```python\nprint('x')\n```"] * blocks)
    (skill_dir / "SKILL.md").write_text(
        f'---\nname: {name}\ndescription: "Use when checking code block thresholds."\n---\n\n'
        "# Skill\n\n## Usage\n\nRun it.\n\n" + body + "\n\n## Output format\n\nReturns JSON.\n"
    )
    return skill_dir


class TestCodeBlockThresholds:
    """The rubric states these thresholds in code blocks, not fence delimiters."""

    def test_two_blocks_earn_the_orchestration_bonus_that_one_does_not(self, tmp_path: Path):
        analyzer = StaticAnalyzer()
        one = analyzer.analyze_skill(_make_skill_with_code_blocks(tmp_path, 1, "one-block"))
        two = analyzer.analyze_skill(_make_skill_with_code_blocks(tmp_path, 2, "two-blocks"))
        one_score = one.sub_scores["orchestration_wiring"]
        two_score = two.sub_scores["orchestration_wiring"]
        assert two_score - one_score == pytest.approx(0.05)

    def test_five_blocks_reach_a_tier_three_blocks_do_not(self, tmp_path: Path):
        analyzer = StaticAnalyzer()
        three = analyzer.analyze_skill(_make_skill_with_code_blocks(tmp_path, 3, "three-blocks"))
        five = analyzer.analyze_skill(_make_skill_with_code_blocks(tmp_path, 5, "five-blocks"))
        three_score = three.sub_scores["structural_completeness"]
        five_score = five.sub_scores["structural_completeness"]
        assert five_score - three_score == pytest.approx(0.05)


class TestTriggerPattern:
    """Regression coverage for the broadened trigger-phrase matcher.

    plugin-dev's canonical recommendation is third-person ("This skill should be
    used when …"), and several real-world plugins use prepositional triggers
    ("Use after …", "Use before …"). The pre-2026 regex only matched the
    imperative "Use when …" form, which produced false-positive MISSING_TRIGGER
    flags against Anthropic's own examples.
    """

    @pytest.mark.parametrize(
        "description",
        [
            "Use when testing plugin-eval.",
            "Use this skill when scaffolding plugins.",
            "This skill should be used when the user asks to 'create a hook'.",
            "Used when several attempts have failed in a row.",
            "Use after editing the source-of-truth files, before committing.",
            "Use before declaring a task complete after a hard debugging session.",
            "Use immediately before a commit, push, or edit-after-failure.",
            "Use whenever you are asked to plan inside a Paperclip company.",
            "Auto-loads when working on test files.",
            "Trigger when a Bash command fails three times in a row.",
            "Use PROACTIVELY before merging.",
        ],
    )
    def test_pattern_matches_canonical_forms(self, description: str) -> None:
        assert _TRIGGER_PATTERN.search(description), (
            f"Expected trigger phrase to match in: {description!r}"
        )

    @pytest.mark.parametrize(
        "description",
        [
            "A skill.",
            "Provides hook guidance.",
            "Returns the current timestamp.",
            "Performs static analysis on plugin directories.",
        ],
    )
    def test_pattern_rejects_descriptions_without_trigger(self, description: str) -> None:
        assert not _TRIGGER_PATTERN.search(description), (
            f"Did not expect trigger match in: {description!r}"
        )

    def test_third_person_skill_does_not_flag_missing_trigger(self, tmp_path: Path) -> None:
        """Anthropic plugin-dev's canonical phrasing must not be flagged."""
        skill_dir = _make_skill(
            tmp_path,
            "This skill should be used when the user asks to 'create a hook', "
            "'add a PreToolUse hook', or 'validate tool use'.",
        )
        analyzer = StaticAnalyzer()
        result = analyzer.analyze_skill(skill_dir)
        flags = [ap.flag for ap in result.anti_patterns]
        assert "MISSING_TRIGGER" not in flags

    def test_prepositional_trigger_does_not_flag_missing_trigger(self, tmp_path: Path) -> None:
        skill_dir = _make_skill(
            tmp_path,
            "Self-check before a single risky action. Use immediately before a "
            "commit, push, edit-after-failure, or skip-a-verification step.",
        )
        analyzer = StaticAnalyzer()
        result = analyzer.analyze_skill(skill_dir)
        flags = [ap.flag for ap in result.anti_patterns]
        assert "MISSING_TRIGGER" not in flags


def _make_skill_with_frontmatter(
    tmp_path: Path, frontmatter_lines: list[str], name: str = "test-skill"
) -> Path:
    skill_dir = tmp_path / name
    skill_dir.mkdir()
    frontmatter = "\n".join(frontmatter_lines)
    (skill_dir / "SKILL.md").write_text(
        f"---\n{frontmatter}\n---\n\n# Skill\n\n## Overview\n\nBody.\n"
    )
    return skill_dir


class TestTriggerExemptions:
    """`disable-model-invocation: true` and `paths:` frontmatter should exempt
    a skill from the MISSING_TRIGGER check, because those skills are not
    auto-invoked from the description.
    """

    def test_disable_model_invocation_exempts_skill(self, tmp_path: Path) -> None:
        skill_dir = _make_skill_with_frontmatter(
            tmp_path,
            [
                "name: setup",
                "description: One-time setup that adds .claude/state/ to the project's .gitignore.",
                "disable-model-invocation: true",
            ],
        )
        analyzer = StaticAnalyzer()
        result = analyzer.analyze_skill(skill_dir)
        flags = [ap.flag for ap in result.anti_patterns]
        assert "MISSING_TRIGGER" not in flags, (
            "Slash-only skills should not be flagged for missing description trigger"
        )

    def test_paths_auto_load_exempts_skill(self, tmp_path: Path) -> None:
        skill_dir = _make_skill_with_frontmatter(
            tmp_path,
            [
                "name: self-evaluate",
                "description: Self-critical evaluation guard for test/spec files.",
                'paths: "**/*test*,**/*spec*"',
            ],
        )
        analyzer = StaticAnalyzer()
        result = analyzer.analyze_skill(skill_dir)
        flags = [ap.flag for ap in result.anti_patterns]
        assert "MISSING_TRIGGER" not in flags, (
            "Path-triggered skills should not be flagged for missing description trigger"
        )

    def test_disable_model_invocation_false_still_checks_trigger(
        self, tmp_path: Path
    ) -> None:
        skill_dir = _make_skill_with_frontmatter(
            tmp_path,
            [
                "name: model-invocable",
                "description: A description without a trigger phrase whatsoever.",
                "disable-model-invocation: false",
            ],
        )
        analyzer = StaticAnalyzer()
        result = analyzer.analyze_skill(skill_dir)
        flags = [ap.flag for ap in result.anti_patterns]
        assert "MISSING_TRIGGER" in flags, (
            "Model-invocable skills without a trigger phrase must still be flagged"
        )

    def test_empty_paths_value_still_checks_trigger(self, tmp_path: Path) -> None:
        skill_dir = _make_skill_with_frontmatter(
            tmp_path,
            [
                "name: bad-paths",
                "description: Some skill description that lacks the trigger phrase.",
                'paths: ""',
            ],
        )
        analyzer = StaticAnalyzer()
        result = analyzer.analyze_skill(skill_dir)
        flags = [ap.flag for ap in result.anti_patterns]
        assert "MISSING_TRIGGER" in flags
