"""Private directed-graph algorithms for work-type sequencing (`core/sequencing.py`).

Phase 1 (independent foundation): implements deterministic cycle detection and
Kahn's topological ordering using private helpers only. Public `SequencingRule`,
`SequencingRank`, `SequencingCycleError`, and final public signatures remain
deferred pending resolution of D-01 and D-02.
"""
from __future__ import annotations

import heapq
from typing import Iterable


class _CycleFoundError(Exception):
    """Internal exception raised when topological ordering encounters a cycle."""

    def __init__(self, cycle: tuple[int, ...]) -> None:
        self.cycle = cycle
        super().__init__(f"Directed cycle detected: {cycle}")


def _validate_positive_id(value: int, label: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise ValueError(f"{label} must be a positive integer, got {value!r}")
    return value


def _normalize_edges(edges: Iterable[tuple[int, int]]) -> list[tuple[int, int]]:
    unique_edges: set[tuple[int, int]] = set()
    for before_id, after_id in edges:
        _validate_positive_id(before_id, "before_id")
        _validate_positive_id(after_id, "after_id")
        unique_edges.add((before_id, after_id))
    return sorted(unique_edges)


def _normalize_cycle(cycle: list[int]) -> tuple[int, ...]:
    min_pos = cycle.index(min(cycle))
    return tuple(cycle[min_pos:] + cycle[:min_pos])


def _detect_cycle(edges: Iterable[tuple[int, int]]) -> tuple[int, ...] | None:
    """Return a deterministic normalized cycle tuple, or None if acyclic.

    Selection behaviour:
    - Self-loops are detected first in sorted edge order.
    - Otherwise, iterative DFS over sorted nodes and sorted adjacency lists
      determines the first discovered cycle.
    - The selected cycle is normalized so its smallest node ID appears first.
    """
    sorted_edges = _normalize_edges(edges)
    if not sorted_edges:
        return None

    nodes: set[int] = set()
    adjacency: dict[int, list[int]] = {}
    for before_id, after_id in sorted_edges:
        nodes.add(before_id)
        nodes.add(after_id)
        if before_id == after_id:
            return (before_id,)
        adjacency.setdefault(before_id, []).append(after_id)

    # Sort nodes and adjacency lists so DFS traversal is independent of input order.
    sorted_nodes = sorted(nodes)
    for neighbors in adjacency.values():
        neighbors.sort()

    # 0 = unvisited, 1 = visiting (on current stack), 2 = visited
    state: dict[int, int] = {node: 0 for node in sorted_nodes}
    path: list[int] = []

    for start_node in sorted_nodes:
        if state[start_node] != 0:
            continue
        state[start_node] = 1
        path.append(start_node)
        stack: list[tuple[int, int]] = [(start_node, 0)]
        while stack:
            node, idx = stack[-1]
            neighbors = adjacency.get(node, ())
            if idx < len(neighbors):
                stack[-1] = (node, idx + 1)
                nxt = neighbors[idx]
                nxt_state = state[nxt]
                if nxt_state == 1:
                    cycle_start = path.index(nxt)
                    return _normalize_cycle(path[cycle_start:])
                if nxt_state == 0:
                    state[nxt] = 1
                    path.append(nxt)
                    stack.append((nxt, 0))
            else:
                stack.pop()
                path.pop()
                state[node] = 2

    return None


def _topological_ranks(
    node_ids: Iterable[int],
    edges: Iterable[tuple[int, int]],
) -> tuple[tuple[int, int], ...]:
    """Compute deterministic (node_id, rank) pairs via Kahn's algorithm + min-heap.

    Raises ValueError on non-positive IDs or unknown rule endpoints, and raises
    _CycleFoundError if the directed graph contains a cycle.
    """
    unique_nodes = sorted({_validate_positive_id(nid, "node_id") for nid in node_ids})
    node_set = set(unique_nodes)
    sorted_edges = _normalize_edges(edges)

    for before_id, after_id in sorted_edges:
        if before_id not in node_set or after_id not in node_set:
            raise ValueError(
                f"Edge ({before_id}, {after_id}) references unknown node_id not in node_ids"
            )

    if not unique_nodes:
        return ()

    in_degree: dict[int, int] = {nid: 0 for nid in unique_nodes}
    adjacency: dict[int, list[int]] = {nid: [] for nid in unique_nodes}
    for before_id, after_id in sorted_edges:
        adjacency[before_id].append(after_id)
        in_degree[after_id] += 1

    heap: list[int] = [nid for nid in unique_nodes if in_degree[nid] == 0]
    heapq.heapify(heap)

    ordered: list[int] = []
    while heap:
        current = heapq.heappop(heap)
        ordered.append(current)
        for nxt in adjacency[current]:
            in_degree[nxt] -= 1
            if in_degree[nxt] == 0:
                heapq.heappush(heap, nxt)

    if len(ordered) != len(unique_nodes):
        cycle = _detect_cycle(sorted_edges)
        if cycle is None:
            raise RuntimeError(
                "Topological sort incomplete, but no cycle was detected"
            )
        raise _CycleFoundError(cycle)

    return tuple((nid, rank) for rank, nid in enumerate(ordered))
