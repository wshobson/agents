"""Check the RRF implementations shipped in the hybrid-search reference."""

import re
from pathlib import Path
from typing import Any

import pytest

_REFERENCE = (
    Path(__file__).resolve().parents[2]
    / "plugins/llm-application-dev/skills/hybrid-search-implementation/references/details.md"
)


def _example(heading: str) -> dict[str, Any]:
    match = re.search(
        rf"^{re.escape(heading)}\n\n```python\n(.*?)\n```", _REFERENCE.read_text(), re.M | re.S
    )
    assert match is not None
    namespace: dict[str, Any] = {}
    exec(match[1], namespace)
    return namespace


@pytest.mark.parametrize("ids", [("A", "A", "B"), ("A", "B")])
def test_generic_rrf_counts_each_id_once_per_list(ids: tuple[str, ...]) -> None:
    fuse = _example("### Template 1: Reciprocal Rank Fusion")["reciprocal_rank_fusion"]
    dense = [(doc_id, 1.0) for doc_id in ids]
    results = fuse([dense, [], [("B", 1.0)]], weights=[0.5, 0.0, 0.5])

    assert [doc_id for doc_id, _ in results] == ["B", "A"]
    assert dict(results) == pytest.approx({"A": 0.5 / 61, "B": 0.5 / 62 + 0.5 / 61})


@pytest.mark.parametrize("duplicate", [False, True])
def test_pipeline_rrf_keeps_the_highest_ranked_content(duplicate: bool) -> None:
    example = _example("### Template 4: Custom Hybrid RAG Pipeline")
    result = example["SearchResult"]
    pipeline = example["HybridRAGPipeline"](None, None, None)
    dense = [result("A", "First A", 0.98, "vector"), result("B", "Vector B", 0.90, "vector")]
    if duplicate:
        dense.insert(1, result("A", "Later A", 0.94, "vector"))
    sparse = [result("B", "Keyword B", 20, "keyword")]
    if duplicate:
        sparse.append(result("B", "Later B", 10, "keyword"))

    results = pipeline._rrf_fusion(dense, sparse)

    assert [(hit.id, hit.content) for hit in results] == [("B", "Vector B"), ("A", "First A")]
    assert [hit.score for hit in results] == pytest.approx([1 / 62 + 1 / 61, 1 / 61])
