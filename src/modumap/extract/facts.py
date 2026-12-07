"""Plain, serialisable facts extracted from a single Python file."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field


@dataclass
class ImportRec:
    kind: str  # "import" | "from"
    module: str  # module text as written (without leading dots)
    name: str | None  # imported name for "from" imports
    alias: str  # bound local name
    level: int  # relative import level
    line: int
    scope: str  # "" for module scope, otherwise the owning symbol qualname


@dataclass
class Usage:
    expr: str  # dotted expression, e.g. "self.svc.run" or "OrderService"
    line: int
    kind: str  # call | ref | type | decorator | base


@dataclass
class SymbolFacts:
    qualname: str
    name: str
    kind: str  # function | class | method | variable
    line: int  # first line including decorators
    def_line: int
    end_line: int
    complexity: int = 1
    params: int = 0
    is_async: bool = False
    doc: str = ""
    decorators: list[str] = field(default_factory=list)
    decorator_args: list[str] = field(default_factory=list)
    bases: list[str] = field(default_factory=list)
    usages: list[Usage] = field(default_factory=list)
    local_types: dict[str, str] = field(default_factory=dict)  # name -> "T:expr" | "C:expr"
    attr_types: dict[str, str] = field(default_factory=dict)  # classes: self.<attr> -> "T:expr" | "C:expr"
    returns: str = ""  # dotted return annotation (first name)
    var_type: str = ""  # variables: "C:expr" when assigned from a call
    replicable: bool = False  # variables that each module can recreate (e.g. loggers)
    parent: str = ""  # owning class qualname for methods

    @property
    def loc(self) -> int:
        return self.end_line - self.line + 1


@dataclass
class FileFacts:
    module: str
    rel: str
    sha: str
    loc: int
    doc: str = ""
    imports: list[ImportRec] = field(default_factory=list)
    symbols: list[SymbolFacts] = field(default_factory=list)
    module_usages: list[Usage] = field(default_factory=list)
    string_refs: list[tuple[str, int]] = field(default_factory=list)
    exports: list[str] = field(default_factory=list)  # names in __all__
    sections: list[tuple[int, str]] = field(default_factory=list)  # comment banners: (line, title)
    has_main_guard: bool = False
    error: str = ""

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> FileFacts:
        symbols = []
        for s in data.get("symbols", []):
            s = dict(s)
            s["usages"] = [Usage(**u) for u in s.get("usages", [])]
            symbols.append(SymbolFacts(**s))
        return cls(
            module=data["module"],
            rel=data["rel"],
            sha=data["sha"],
            loc=data["loc"],
            doc=data.get("doc", ""),
            imports=[ImportRec(**i) for i in data.get("imports", [])],
            symbols=symbols,
            module_usages=[Usage(**u) for u in data.get("module_usages", [])],
            string_refs=[(s, int(n)) for s, n in data.get("string_refs", [])],
            exports=list(data.get("exports", [])),
            sections=[(int(n), str(t)) for n, t in data.get("sections", [])],
            has_main_guard=bool(data.get("has_main_guard", False)),
            error=data.get("error", ""),
        )
