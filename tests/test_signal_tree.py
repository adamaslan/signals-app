"""Tests for the signal lineage tree data model."""
from __future__ import annotations

import pytest
from pydantic import ValidationError

from signals_app.schemas.signal_output import SignalDirection, Timeframe
from signals_app.schemas.signal_tree import LineageRelation, SignalNode, SignalTree


def _node(signal_id: str, parent_id: str | None = None, **kw) -> SignalNode:
    relation = kw.pop("relation", LineageRelation.refines if parent_id else None)
    return SignalNode(
        signal_id=signal_id,
        parent_id=parent_id,
        relation=relation,
        ticker="AAPL",
        timeframe=kw.pop("timeframe", Timeframe.one_day),
        direction=kw.pop("direction", SignalDirection.buy),
        confidence=kw.pop("confidence", 0.5),
        created_at="2026-12-12T00:00:00Z",
    )


@pytest.fixture
def tree() -> SignalTree:
    #  a ─┬─ b ── d
    #     └─ c
    #  e
    return SignalTree(
        nodes=[_node("a"), _node("b", "a"), _node("c", "a"), _node("d", "b"), _node("e")]
    )


def test_roots_children_and_get(tree: SignalTree) -> None:
    assert [n.signal_id for n in tree.roots()] == ["a", "e"]
    assert [n.signal_id for n in tree.children("a")] == ["b", "c"]
    assert tree.children("d") == []
    assert tree.get("d").parent_id == "b"
    assert tree.get("zzz") is None


def test_lineage_descendants_and_depth(tree: SignalTree) -> None:
    assert [n.signal_id for n in tree.lineage("d")] == ["a", "b", "d"]
    assert [n.signal_id for n in tree.descendants("a")] == ["b", "d", "c"]
    assert [tree.depth(i) for i in ("a", "b", "d", "e")] == [0, 1, 2, 0]
    assert tree.lineage("zzz") == []
    assert tree.depth("zzz") == -1


def test_empty_tree_is_valid() -> None:
    t = SignalTree()
    assert t.roots() == []


def test_duplicate_ids_rejected() -> None:
    with pytest.raises(ValidationError, match="duplicate signal_id"):
        SignalTree(nodes=[_node("a"), _node("a")])


def test_unknown_parent_rejected() -> None:
    with pytest.raises(ValidationError, match="unknown parent_id"):
        SignalTree(nodes=[_node("b", "missing")])


def test_cycle_rejected() -> None:
    with pytest.raises(ValidationError, match="cycle"):
        SignalTree(nodes=[_node("a", "b"), _node("b", "a")])


def test_self_parent_rejected() -> None:
    with pytest.raises(ValidationError, match="own parent"):
        _node("a", "a")


def test_root_with_relation_rejected() -> None:
    with pytest.raises(ValidationError, match="root signal cannot have a relation"):
        _node("a", relation=LineageRelation.confirms)


@pytest.mark.parametrize("confidence", [0.0, 1.0])
def test_confidence_must_be_strictly_between_zero_and_one(confidence: float) -> None:
    with pytest.raises(ValidationError):
        _node("a", confidence=confidence)


def test_round_trips_through_json(tree: SignalTree) -> None:
    assert SignalTree.model_validate_json(tree.model_dump_json()) == tree
