"""In-memory graph model and its JSON representation."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import asdict, dataclass, field

CONFIDENCE_RANK = {"resolved": 3, "inferred": 2, "ambiguous": 1}
DEPENDENCY_EDGES = ("calls", "references", "uses_type", "inherits", "reads_global", "decorated_by")


@dataclass
class Node:
    id: str
    kind: str  # module | class | function | method | variable | external
    name: str
    module: str = ""
    qualname: str = ""
    file: str = ""
    line: int = 0
    end_line: int = 0
    loc: int = 0
    complexity: int = 0
    params: int = 0
    doc: str = ""
    is_test: bool = False
    is_async: bool = False
    is_private: bool = False
    parent: str = ""
    decorators: list[str] = field(default_factory=list)
    entrypoint: dict | None = None
    stdlib: bool = False
    replicable: bool = False
    uses_bindings: list[str] = field(default_factory=list)
    externals: list[str] = field(default_factory=list)
    context: str = ""
    extra: dict = field(default_factory=dict)

    @property
    def unit(self) -> str:
        """The movable unit: methods move with their class."""
        return self.parent if self.kind == "method" else self.id


@dataclass
class Edge:
    source: str
    target: str
    type: str
    count: int = 1
    lines: list[int] = field(default_factory=list)
    confidence: str = "resolved"


class Graph:
    def __init__(self) -> None:
        self.nodes: dict[str, Node] = {}
        self.edges: dict[tuple[str, str, str], Edge] = {}
        self.meta: dict = {}
        self.string_refs: list[dict] = []
        self._out: dict[str, list[Edge]] | None = None
        self._in: dict[str, list[Edge]] | None = None

    # ---- mutation ------------------------------------------------------
    def add_node(self, node: Node) -> Node:
        self.nodes.setdefault(node.id, node)
        self._out = self._in = None
        return self.nodes[node.id]

    def add_edge(self, source: str, target: str, etype: str, line: int = 0, confidence: str = "resolved") -> None:
        if source == target:
            return
        key = (source, target, etype)
        edge = self.edges.get(key)
        if edge is None:
            edge = Edge(source, target, etype, count=0, confidence=confidence)
            self.edges[key] = edge
            self._out = self._in = None
        edge.count += 1
        if line and len(edge.lines) < 8 and line not in edge.lines:
            edge.lines.append(line)
        if CONFIDENCE_RANK[confidence] > CONFIDENCE_RANK[edge.confidence]:
            edge.confidence = confidence

    # ---- queries -------------------------------------------------------
    def _index(self) -> None:
        out: dict[str, list[Edge]] = defaultdict(list)
        inc: dict[str, list[Edge]] = defaultdict(list)
        for edge in self.edges.values():
            out[edge.source].append(edge)
            inc[edge.target].append(edge)
        self._out, self._in = out, inc

    def out_edges(self, node_id: str, types: tuple[str, ...] | None = None) -> list[Edge]:
        if self._out is None:
            self._index()
        edges = self._out.get(node_id, [])  # type: ignore[union-attr]
        return [e for e in edges if types is None or e.type in types]

    def in_edges(self, node_id: str, types: tuple[str, ...] | None = None) -> list[Edge]:
        if self._in is None:
            self._index()
        edges = self._in.get(node_id, [])  # type: ignore[union-attr]
        return [e for e in edges if types is None or e.type in types]

    def symbols(self, include_tests: bool = False) -> list[Node]:
        return [
            n
            for n in self.nodes.values()
            if n.kind in ("class", "function", "method", "variable") and (include_tests or not n.is_test)
        ]

    def modules(self, include_tests: bool = True) -> list[Node]:
        return [n for n in self.nodes.values() if n.kind == "module" and (include_tests or not n.is_test)]

    # ---- serialisation -------------------------------------------------
    def to_dict(self) -> dict:
        nodes = []
        for n in self.nodes.values():
            d = asdict(n)
            nodes.append({k: v for k, v in d.items() if v not in ("", None, [], {}, False) or k in ("id", "kind")})
        edges = [asdict(e) for e in self.edges.values()]
        return {"meta": self.meta, "nodes": nodes, "edges": edges, "string_refs": self.string_refs}

    @classmethod
    def from_dict(cls, data: dict) -> Graph:
        g = cls()
        g.meta = data.get("meta", {})
        names = set(Node.__dataclass_fields__)
        for nd in data.get("nodes", []):
            g.nodes[nd["id"]] = Node(**{k: v for k, v in nd.items() if k in names})
        for ed in data.get("edges", []):
            e = Edge(**ed)
            g.edges[(e.source, e.target, e.type)] = e
        g.string_refs = data.get("string_refs", [])
        return g
