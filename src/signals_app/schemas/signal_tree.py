"""Signal lineage tree — parent/child relationships between signals.

A signal can be derived from, confirmed by, or superseded by other signals
(e.g. a 1D signal refining a 1M signal, or today's call replacing yesterday's).
This module models that lineage as a forest of ``SignalNode`` records held in a
validated ``SignalTree``. It is a pure data model: no I/O, no persistence, and
no rendering — the tree-view component and history panel build on top of it.

Invariants enforced at construction:
    * node ids are unique,
    * every ``parent_id`` refers to a node in the tree,
    * no node is its own ancestor (no cycles).
"""
from __future__ import annotations

from enum import Enum

from pydantic import BaseModel, Field, model_validator

from .signal_output import SignalDirection, Timeframe


class LineageRelation(str, Enum):
    """How a child signal relates to its parent."""

    refines = "refines"
    confirms = "confirms"
    contradicts = "contradicts"
    supersedes = "supersedes"


class SignalNode(BaseModel):
    """One signal in the lineage tree.

    Attributes:
        signal_id: Unique id of this signal within the tree.
        parent_id: ``signal_id`` of the parent, or None for a root.
        relation: How this node relates to its parent; must be None for a root.
        ticker: Stock symbol the signal is for.
        timeframe: Analysis timeframe the signal covers.
        direction: Directional call.
        confidence: Float strictly between 0 and 1.
        created_at: ISO timestamp of when the signal was produced.
    """

    signal_id: str = Field(min_length=1)
    parent_id: str | None = None
    relation: LineageRelation | None = None
    ticker: str
    timeframe: Timeframe
    direction: SignalDirection
    confidence: float = Field(gt=0.0, lt=1.0)
    created_at: str = ""

    @model_validator(mode="after")
    def parent_and_relation_agree(self) -> SignalNode:
        """A node cannot be its own parent, and only children carry a relation."""
        if self.parent_id is not None and self.parent_id == self.signal_id:
            raise ValueError("a signal cannot be its own parent")
        if self.parent_id is None and self.relation is not None:
            raise ValueError("a root signal cannot have a relation")
        return self


class SignalTree(BaseModel):
    """A forest of signal nodes linked by ``parent_id``."""

    nodes: list[SignalNode] = Field(default_factory=list)

    @model_validator(mode="after")
    def valid_forest(self) -> SignalTree:
        """Validate unique ids, existing parents, and acyclicity."""
        by_id: dict[str, SignalNode] = {}
        for node in self.nodes:
            if node.signal_id in by_id:
                raise ValueError(f"duplicate signal_id: {node.signal_id}")
            by_id[node.signal_id] = node
        for node in self.nodes:
            if node.parent_id is not None and node.parent_id not in by_id:
                raise ValueError(
                    f"signal {node.signal_id} has unknown parent_id: {node.parent_id}"
                )
        for node in self.nodes:
            seen = {node.signal_id}
            cursor = node
            while cursor.parent_id is not None:
                if cursor.parent_id in seen:
                    raise ValueError(f"cycle detected at signal {node.signal_id}")
                seen.add(cursor.parent_id)
                cursor = by_id[cursor.parent_id]
        return self

    def get(self, signal_id: str) -> SignalNode | None:
        """Return the node with this id, or None."""
        return next((n for n in self.nodes if n.signal_id == signal_id), None)

    def roots(self) -> list[SignalNode]:
        """Nodes with no parent, in insertion order."""
        return [n for n in self.nodes if n.parent_id is None]

    def children(self, signal_id: str) -> list[SignalNode]:
        """Direct children of a node, in insertion order."""
        return [n for n in self.nodes if n.parent_id == signal_id]

    def lineage(self, signal_id: str) -> list[SignalNode]:
        """Path from the root down to this node, inclusive. Empty if unknown."""
        node = self.get(signal_id)
        path: list[SignalNode] = []
        while node is not None:
            path.append(node)
            node = self.get(node.parent_id) if node.parent_id is not None else None
        return path[::-1]

    def descendants(self, signal_id: str) -> list[SignalNode]:
        """All nodes below this one, depth-first, excluding the node itself."""
        out: list[SignalNode] = []
        for child in self.children(signal_id):
            out.append(child)
            out.extend(self.descendants(child.signal_id))
        return out

    def depth(self, signal_id: str) -> int:
        """Number of edges from the root to this node (root = 0). -1 if unknown."""
        return len(self.lineage(signal_id)) - 1
