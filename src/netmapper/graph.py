"""The three graph questions a network plan has to answer, written out rather
than imported (decision 0018).

- Which parts are not connected to each other?
- Which single device, if it went, would split the network?
- Which single link, if it went, would split the network?

All three are one depth-first search, done iteratively so a 150-node plan with
a long chain cannot hit the recursion limit, and with neighbours visited in
sorted order so the answers are identical run to run.

Articulation points and bridges are Hopcroft and Tarjan's: number the nodes in
the order the search reaches them (`index`), and track for each node the lowest
index reachable from its subtree without using the edge it was reached by
(`low`). A child whose `low` is not below its parent's `index` cannot get back
above the parent - so the parent is a cut vertex, and if the child cannot even
get back to the parent, the edge between them is a bridge.
"""

from __future__ import annotations

from collections.abc import Iterable


class Graph:
    """An undirected graph of device ids. Parallel links collapse to one edge."""

    def __init__(self) -> None:
        self._adjacent: dict[str, set[str]] = {}

    @classmethod
    def of(cls, nodes: Iterable[str], edges: Iterable[tuple[str, str]]) -> Graph:
        graph = cls()
        for node in nodes:
            graph.add_node(node)
        for a, b in edges:
            graph.add_edge(a, b)
        return graph

    def add_node(self, node: str) -> None:
        self._adjacent.setdefault(node, set())

    def add_edge(self, a: str, b: str) -> None:
        if a == b:
            return  # a device linked to itself tells the plan nothing
        self.add_node(a)
        self.add_node(b)
        self._adjacent[a].add(b)
        self._adjacent[b].add(a)

    @property
    def nodes(self) -> list[str]:
        return sorted(self._adjacent)

    def neighbours(self, node: str) -> list[str]:
        return sorted(self._adjacent.get(node, ()))

    def degree(self, node: str) -> int:
        return len(self._adjacent.get(node, ()))

    def without(self, node: str) -> Graph:
        other = Graph()
        for current, neighbours in self._adjacent.items():
            if current == node:
                continue
            other.add_node(current)
            for neighbour in neighbours:
                if neighbour != node:
                    other.add_edge(current, neighbour)
        return other

    # ------------------------------------------------------------- components

    def components(self) -> list[list[str]]:
        """Connected parts, largest first, each sorted, ties broken by first member."""
        seen: set[str] = set()
        found: list[list[str]] = []
        for start in self.nodes:
            if start in seen:
                continue
            stack = [start]
            seen.add(start)
            component = []
            while stack:
                node = stack.pop()
                component.append(node)
                for neighbour in self.neighbours(node):
                    if neighbour not in seen:
                        seen.add(neighbour)
                        stack.append(neighbour)
            found.append(sorted(component))
        found.sort(key=lambda c: (-len(c), c[0]))
        return found

    def connected(self) -> bool:
        return len(self.components()) <= 1

    # ------------------------------------------------- cut vertices and bridges

    def articulation_points(self) -> list[str]:
        return sorted(self._search().articulation)

    def bridges(self) -> list[tuple[str, str]]:
        return sorted(self._search().bridges)

    def _search(self) -> _Search:
        state = _Search()
        for root in self.nodes:
            if root not in state.index:
                self._visit_from(root, state)
        return state

    def _visit_from(self, root: str, state: _Search) -> None:
        """One iterative depth-first search over the component holding `root`.

        Each stack frame is a node plus an iterator over the neighbours still to
        try, so the "after the child returns" work - propagating `low` upward,
        and deciding cut vertex and bridge - happens when a frame is popped.
        """
        state.enter(root)
        parent: dict[str, str | None] = {root: None}
        root_children = 0
        stack: list[tuple[str, list[str], int]] = [(root, self.neighbours(root), 0)]

        while stack:
            node, neighbours, position = stack.pop()
            if position < len(neighbours):
                stack.append((node, neighbours, position + 1))
                neighbour = neighbours[position]
                if neighbour == parent[node]:
                    continue  # the edge we arrived by is not a way back
                if neighbour in state.index:
                    state.low[node] = min(state.low[node], state.index[neighbour])
                    continue
                parent[neighbour] = node
                if node == root:
                    root_children += 1
                state.enter(neighbour)
                stack.append((neighbour, self.neighbours(neighbour), 0))
                continue

            # Every neighbour tried: fold this node into its parent.
            above = parent[node]
            if above is None:
                continue
            state.low[above] = min(state.low[above], state.low[node])
            if state.low[node] > state.index[above]:
                state.bridges.add(tuple(sorted((above, node))))  # type: ignore[arg-type]
            if above != root and state.low[node] >= state.index[above]:
                state.articulation.add(above)

        # The root is a cut vertex only if the search had to restart from it.
        if root_children > 1:
            state.articulation.add(root)


class _Search:
    """The depth-first numbering, shared across the components of one search."""

    def __init__(self) -> None:
        self.index: dict[str, int] = {}
        self.low: dict[str, int] = {}
        self.articulation: set[str] = set()
        self.bridges: set[tuple[str, str]] = set()
        self._next = 0

    def enter(self, node: str) -> None:
        self.index[node] = self.low[node] = self._next
        self._next += 1
