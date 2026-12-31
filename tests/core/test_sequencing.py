"""Unit tests for private directed-graph algorithms in `core/sequencing.py`."""
import unittest

from core.sequencing import _CycleFoundError, _detect_cycle, _topological_ranks


class SequencingGraphAlgorithmTests(unittest.TestCase):
    def _assert_valid_cycle(
        self, cycle: tuple[int, ...] | None, edges: list[tuple[int, int]]
    ) -> None:
        self.assertIsNotNone(cycle)
        assert cycle is not None
        self.assertGreaterEqual(len(cycle), 1)
        self.assertEqual(len(set(cycle)), len(cycle))
        edge_set = set(edges)
        for idx, node in enumerate(cycle):
            nxt = cycle[(idx + 1) % len(cycle)]
            self.assertIn((node, nxt), edge_set)

    def test_empty_graph(self) -> None:
        self.assertIsNone(_detect_cycle([]))
        self.assertEqual(_topological_ranks([], []), ())

    def test_single_node(self) -> None:
        self.assertEqual(_topological_ranks([5], []), ((5, 0),))

    def test_disconnected_dag(self) -> None:
        ranks = _topological_ranks([10, 2, 7, 1], [(10, 7)])
        self.assertEqual(ranks, ((1, 0), (2, 1), (10, 2), (7, 3)))

    def test_linear_chain(self) -> None:
        ranks = _topological_ranks([3, 1, 2], [(3, 1), (1, 2)])
        self.assertEqual(ranks, ((3, 0), (1, 1), (2, 2)))

    def test_diamond_graph_min_heap_tie_breaking(self) -> None:
        # 1 -> 4, 1 -> 2, 4 -> 3, 2 -> 3 => 2 must precede 4 by min-heap tie-break
        ranks = _topological_ranks([1, 2, 3, 4], [(1, 4), (1, 2), (4, 3), (2, 3)])
        self.assertEqual(ranks, ((1, 0), (2, 1), (4, 2), (3, 3)))

    def test_min_heap_beats_fifo_ordering(self) -> None:
        # FIFO would pop 2, enqueue 1 at back, and emit [2, 3, 4, 1].
        # Min-heap must emit [2, 1, 3, 4].
        ranks = _topological_ranks([1, 2, 3, 4], [(2, 1)])
        self.assertEqual(ranks, ((2, 0), (1, 1), (3, 2), (4, 3)))

    def test_duplicate_nodes_and_edges(self) -> None:
        self.assertIsNone(_detect_cycle([(2, 1), (2, 1)]))
        ranks = _topological_ranks([2, 1, 2], [(2, 1), (2, 1)])
        self.assertEqual(ranks, ((2, 0), (1, 1)))

    def test_self_loop(self) -> None:
        self.assertEqual(_detect_cycle([(3, 3)]), (3,))
        with self.assertRaises(_CycleFoundError) as ctx:
            _topological_ranks([1, 3], [(3, 3)])
        self.assertEqual(ctx.exception.cycle, (3,))

    def test_two_node_cycle(self) -> None:
        self.assertEqual(_detect_cycle([(2, 1), (1, 2)]), (1, 2))
        with self.assertRaises(_CycleFoundError) as ctx:
            _topological_ranks([1, 2], [(2, 1), (1, 2)])
        self.assertEqual(ctx.exception.cycle, (1, 2))

    def test_multi_node_cycle_normalized_to_smallest_node(self) -> None:
        edges = [(3, 1), (1, 2), (2, 3)]
        cycle = _detect_cycle(edges)
        self.assertEqual(cycle, (1, 2, 3))
        self._assert_valid_cycle(cycle, edges)
        with self.assertRaises(_CycleFoundError) as ctx:
            _topological_ranks([1, 2, 3], edges)
        self.assertEqual(ctx.exception.cycle, (1, 2, 3))

    def test_tail_into_cycle_excludes_tail(self) -> None:
        edges = [(1, 2), (2, 3), (3, 4), (4, 2)]
        cycle = _detect_cycle(edges)
        self.assertEqual(cycle, (2, 3, 4))
        self.assertNotIn(1, cycle or ())
        self._assert_valid_cycle(cycle, edges)

    def test_cycle_normalization_when_entered_at_non_minimum_node(self) -> None:
        edges = [(1, 3), (3, 2), (2, 4), (4, 3)]
        cycle = _detect_cycle(edges)
        self.assertEqual(cycle, (2, 4, 3))
        self._assert_valid_cycle(cycle, edges)

    def test_multiple_cycles_selection_and_permutations(self) -> None:
        # Self-loop is detected first in sorted edge order even alongside another cycle.
        self_and_cycle_a = [(1, 2), (2, 3), (3, 1), (4, 4)]
        self_and_cycle_b = [(4, 4), (3, 1), (2, 3), (1, 2)]
        self.assertEqual(_detect_cycle(self_and_cycle_a), (4,))
        self.assertEqual(_detect_cycle(self_and_cycle_b), (4,))
        self._assert_valid_cycle(_detect_cycle(self_and_cycle_a), self_and_cycle_a)

        # Two independent non-self-loop cycles: sorted DFS selects (1, 2).
        two_cycles_a = [(3, 4), (4, 3), (1, 2), (2, 1)]
        two_cycles_b = [(2, 1), (4, 3), (1, 2), (3, 4)]
        self.assertEqual(_detect_cycle(two_cycles_a), (1, 2))
        self.assertEqual(_detect_cycle(two_cycles_b), (1, 2))
        self._assert_valid_cycle(_detect_cycle(two_cycles_a), two_cycles_a)

    def test_deep_directed_cycle_avoids_recursion_error(self) -> None:
        size = 1500
        edges = [(i, i + 1) for i in range(1, size)] + [(size, 1)]
        expected = tuple(range(1, size + 1))
        cycle = _detect_cycle(edges)
        self.assertEqual(cycle, expected)
        self._assert_valid_cycle(cycle, edges)
        with self.assertRaises(_CycleFoundError) as ctx:
            _topological_ranks(range(1, size + 1), edges)
        self.assertEqual(ctx.exception.cycle, expected)

    def test_cycle_in_disconnected_component(self) -> None:
        edges = [(1, 2), (5, 4), (4, 6), (6, 5)]
        self.assertEqual(_detect_cycle(edges), (4, 6, 5))
        with self.assertRaises(_CycleFoundError) as ctx:
            _topological_ranks([1, 2, 4, 5, 6], edges)
        self.assertEqual(ctx.exception.cycle, (4, 6, 5))

    def test_invalid_ids_rejected(self) -> None:
        for bad_id in (0, -1, True):
            with self.assertRaises(ValueError):
                _detect_cycle([(bad_id, 1)])
            with self.assertRaises(ValueError):
                _detect_cycle([(1, bad_id)])
            with self.assertRaises(ValueError):
                _topological_ranks([bad_id], [])

    def test_unknown_endpoints_rejected(self) -> None:
        with self.assertRaises(ValueError):
            _topological_ranks([1, 2], [(1, 3)])
        with self.assertRaises(ValueError):
            _topological_ranks([1, 2], [(3, 2)])

    def test_deterministic_output_across_input_orders(self) -> None:
        edges_a = [(4, 2), (5, 3), (2, 1), (5, 2)]
        edges_b = [(5, 2), (2, 1), (5, 3), (4, 2)]
        self.assertEqual(
            _topological_ranks([1, 2, 3, 4, 5], edges_a),
            _topological_ranks([5, 3, 1, 4, 2], edges_b),
        )

        cycle_edges_a = [(8, 3), (3, 5), (5, 8), (1, 2)]
        cycle_edges_b = [(1, 2), (5, 8), (8, 3), (3, 5)]
        self.assertEqual(_detect_cycle(cycle_edges_a), (3, 5, 8))
        self.assertEqual(_detect_cycle(cycle_edges_b), (3, 5, 8))
