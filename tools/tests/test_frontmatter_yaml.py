"""Round-trip tests for YAML scalar escaping and single-quoted frontmatter parsing.

Kept separate from `tools/tests/test_adapters.py` so fixes to `tools/adapters/base.py`
and `tools/adapters/antigravity.py` stay conflict-free with in-flight Codex adapter PRs.
"""

from __future__ import annotations

import pytest
import yaml
from tools.adapters.antigravity import _antigravity_frontmatter, _yaml_flow_scalar
from tools.adapters.base import parse_frontmatter, yaml_scalar
from tools.adapters.capabilities import resolve_model


class TestYamlScalarEscaping:
    @pytest.mark.parametrize(
        "value",
        [
            "foo:",
            "v1:",
            ":",
            "key: value",
            "a\rb",
            "a\tb",
            "a\nb",
            "line1\r\nline2",
            "a\x00b",
            "a\x07b",
            "a\x0bb",
            "a\x0cb",
            "a\x1fb",
            "a\x7fb",
            'mix "quotes" \\ backslash\tand\nnewline',
            "leading # comment",
            "trailing # hash",
            "true",
            "null",
            "123",
            "",
            "  padded  ",
        ],
    )
    def test_yaml_scalar_round_trips_via_pyyaml(self, value: str):
        emitted = f"k: {yaml_scalar(value)}"
        loaded = yaml.safe_load(emitted)
        assert loaded == {"k": value}
        assert isinstance(loaded["k"], str)

    @pytest.mark.parametrize(
        "value",
        [
            "hello world",
            "Use when testing.",
            "claude-sonnet-5",
            "foo:bar",
            ".gitignore",
        ],
    )
    def test_yaml_scalar_leaves_plain_values_unquoted(self, value: str):
        assert yaml_scalar(value) == value


class TestAntigravityFlowScalar:
    @pytest.mark.parametrize(
        "value",
        [
            "foo:",
            "a, b",
            "a [b]",
            "a {b}",
            "a, \rb",
            "a, \tb",
            "a, \nb",
            "a, \x00b",
            "a, \x1fb",
            "a, \x7fb",
            'a, "quoted" \\ slash',
            "a\tb",
            "a\rb",
        ],
    )
    def test_flow_scalar_round_trips_as_str_list(self, value: str):
        block = _antigravity_frontmatter({"tools": [value]})
        body = block[len("---\n") : -len("\n---")]
        loaded = yaml.safe_load(body)
        assert loaded == {"tools": [value]}
        assert isinstance(loaded["tools"][0], str)

    def test_flow_scalar_direct_trailing_colon_not_mapping(self):
        loaded = yaml.safe_load(f"k: [{_yaml_flow_scalar('foo:')}]")
        assert loaded == {"k": ["foo:"]}
        assert not isinstance(loaded["k"][0], dict)


class TestParseFrontmatterSingleQuotes:
    def test_single_quoted_model_resolves_without_fallback_warning(self):
        fm, body = parse_frontmatter("---\nmodel: 'haiku'\ntools: ['Read']\n---\nbody")
        assert fm["model"] == "haiku"
        assert fm["tools"] == ["Read"]
        assert body == "body"
        model, warning = resolve_model("codex", fm["model"])
        assert model == "gpt-5.4-mini"
        assert warning is None

    def test_single_quoted_escaped_apostrophe_unescapes(self):
        fm, _ = parse_frontmatter("---\ndescription: 'It''s working'\n---\nbody")
        assert fm["description"] == "It's working"

    def test_single_quoted_empty_string_unwraps_to_empty(self):
        fm, _ = parse_frontmatter("---\ndescription: ''\nname: demo\n---\nbody")
        assert fm["description"] == ""
        assert fm["name"] == "demo"

    def test_single_quoted_value_preserves_inner_double_quotes(self):
        fm, _ = parse_frontmatter("""---\ndescription: '"quoted"'\n---\nbody""")
        assert fm["description"] == '"quoted"'

    @pytest.mark.parametrize("inner", ["[", "[a, b]"])
    def test_single_quoted_bracket_value_stays_a_string(self, inner: str):
        fm, _ = parse_frontmatter(f"---\ndescription: '{inner}'\n---\nbody")
        assert fm["description"] == inner

    @pytest.mark.parametrize(
        "raw",
        [
            "'foo' and 'bar'",
            "'unterminated",
            "trailing'",
            "'''",
        ],
    )
    def test_non_single_quoted_scalar_is_not_stripped(self, raw: str):
        fm, _ = parse_frontmatter(f"---\ndescription: {raw}\n---\nbody")
        assert fm["description"] == raw

    def test_superself_style_single_quoted_description_unwraps(self):
        desc_text = (
            "Use when a project keeps its state in Superself "
            "(a `<!-- superself:begin` block in AGENTS.md or CLAUDE.md): "
            "read `self context` at session start."
        )
        fm, _ = parse_frontmatter(f"---\nname: superself\ndescription: '{desc_text}'\n---\nbody")
        assert fm["description"] == desc_text
