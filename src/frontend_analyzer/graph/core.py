from __future__ import annotations

from collections import deque
from dataclasses import asdict, dataclass, field
from typing import Any, Iterable


@dataclass(slots=True)
class GraphNode:
    id: str
    kind: str
    name: str
    file: str | None = None
    line: int | None = None
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class GraphEdge:
    source: str
    target: str
    kind: str
    metadata: dict[str, Any] = field(default_factory=dict)


class DependencyGraph:
    def __init__(self) -> None:
        self.nodes: dict[str, GraphNode] = {}
        self.edges: list[GraphEdge] = []
        self._out: dict[str, list[GraphEdge]] = {}
        self._in: dict[str, list[GraphEdge]] = {}

    def add_node(self, node: GraphNode) -> None:
        self.nodes[node.id] = node

    def add_edge(self, edge: GraphEdge) -> None:
        # Avoid exact duplicate evidence edges after re-index merges.
        key = (edge.source, edge.target, edge.kind, tuple(sorted(edge.metadata.items())))
        for existing in self._out.get(edge.source, []):
            existing_key = (existing.source, existing.target, existing.kind, tuple(sorted(existing.metadata.items())))
            if existing_key == key:
                return
        self.edges.append(edge)
        self._out.setdefault(edge.source, []).append(edge)
        self._in.setdefault(edge.target, []).append(edge)

    def outgoing(self, node_id: str, kinds: set[str] | None = None) -> list[GraphEdge]:
        items = self._out.get(node_id, [])
        return [e for e in items if kinds is None or e.kind in kinds]

    def incoming(self, node_id: str, kinds: set[str] | None = None) -> list[GraphEdge]:
        items = self._in.get(node_id, [])
        return [e for e in items if kinds is None or e.kind in kinds]

    def bfs(self, starts: Iterable[str], *, direction: str = "out", edge_kinds: set[str] | None = None, max_depth: int = 8) -> dict[str, list[str]]:
        paths: dict[str, list[str]] = {}
        queue: deque[tuple[str, list[str], int]] = deque()
        for start in starts:
            queue.append((start, [start], 0))
            paths[start] = [start]
        while queue:
            current, path, depth = queue.popleft()
            if depth >= max_depth:
                continue
            edges = self.outgoing(current, edge_kinds) if direction == "out" else self.incoming(current, edge_kinds)
            for edge in edges:
                nxt = edge.target if direction == "out" else edge.source
                if nxt in paths:
                    continue
                new_path = path + [nxt]
                paths[nxt] = new_path
                queue.append((nxt, new_path, depth + 1))
        return paths

    def to_dict(self) -> dict[str, Any]:
        return {
            "nodes": [asdict(node) for node in self.nodes.values()],
            "edges": [asdict(edge) for edge in self.edges],
        }
