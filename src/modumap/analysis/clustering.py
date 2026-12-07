"""Group movable units (top-level functions, classes, module variables) into candidate bounded contexts.

Signals:
  * structural: weighted dependency edges (calls, inherits, uses_type, ...), damped for hubs;
  * lexical: TF-IDF similarity of identifier, path, docstring and section-banner tokens;
  * locality: neighbouring definitions in the same file (broken by comment section banners).
Communities come from Louvain with a fixed seed, so results are reproducible.
"""

from __future__ import annotations

import fnmatch
import math
from collections import Counter, defaultdict

import networkx as nx

from modumap.analysis.text import tokens
from modumap.config import Config
from modumap.graph.model import DEPENDENCY_EDGES, Graph, Node

LEXICAL_TOP_K = 4
LEXICAL_MIN_SIM = 0.2
MAX_DF_RATIO = 0.3
EXCLUSIVE_BOOST = 2.5
KERNEL_ID = "shared-kernel"
DOMAIN_THRESHOLD = 6


def units_of(graph: Graph) -> list[Node]:
    return [
        n
        for n in graph.symbols()
        if n.kind in ("function", "class", "variable") and not n.replicable and graph.nodes[n.parent].kind == "module"
    ]


def unit_id(graph: Graph, node_id: str) -> str:
    node = graph.nodes.get(node_id)
    while node is not None and node.kind == "method":
        node = graph.nodes.get(node.parent)
    if node is not None and node.kind == "class" and graph.nodes.get(node.parent, node).kind == "class":
        return unit_id(graph, node.parent)
    return node.id if node is not None else node_id


def _unit_tokens(graph: Graph, unit: Node) -> Counter:
    bag: Counter = Counter()
    for t in tokens(unit.name):
        bag[t] += 1.0
    for t in tokens(unit.module.replace(".", " ")):
        bag[t] += 0.5
    for t in tokens(unit.doc):
        bag[t] += 0.3
    title = unit.extra.get("section_title", "")
    for t in tokens(title):
        bag[t] += 0.6
    if unit.entrypoint and unit.entrypoint.get("arg"):
        for t in tokens(unit.entrypoint["arg"]):
            bag[t] += 0.5
    if unit.kind == "class":
        for e in graph.out_edges(unit.id, ("contains",)):
            for t in tokens(graph.nodes[e.target].name):
                bag[t] += 0.15
    return bag


def _structural_edges(graph: Graph, units: set[str], cfg: Config) -> dict[tuple[str, str], float]:
    raw: dict[tuple[str, str], float] = defaultdict(float)
    fan_in: dict[str, set[str]] = defaultdict(set)
    pairs: list[tuple[str, str, float]] = []
    for e in graph.edges.values():
        if e.type not in DEPENDENCY_EDGES:
            continue
        s, t = unit_id(graph, e.source), unit_id(graph, e.target)
        if s == t or s not in units or t not in units:
            continue
        weight = cfg.edge_weights.get(e.type, 0.3)
        if e.confidence == "ambiguous":
            weight *= 0.5
        weight *= 1 + 0.25 * (min(e.count, 5) - 1)
        pairs.append((s, t, weight))
        fan_in[t].add(s)
    for s, t, w in pairs:
        users = len(fan_in[t])
        # a unit used by a single other unit (private helper/constant) belongs with it
        factor = EXCLUSIVE_BOOST if users == 1 else 1 / math.sqrt(max(1.0, users / 3))
        key = (s, t) if s < t else (t, s)
        raw[key] += w * factor
    return raw


def _lexical_edges(bags: dict[str, Counter], cfg: Config) -> dict[tuple[str, str], float]:
    n = len(bags)
    if n < 2 or cfg.lexical_weight <= 0:
        return {}
    df: Counter = Counter()
    for bag in bags.values():
        df.update(bag.keys())
    vectors: dict[str, dict[str, float]] = {}
    for uid, bag in bags.items():
        vec = {}
        for tok, tf in bag.items():
            if df[tok] < 2 or df[tok] / n > MAX_DF_RATIO:
                continue
            vec[tok] = tf * math.log(n / df[tok])
        norm = math.sqrt(sum(v * v for v in vec.values()))
        if norm:
            vectors[uid] = {k: v / norm for k, v in vec.items()}
    postings: dict[str, list[tuple[str, float]]] = defaultdict(list)
    for uid, vec in vectors.items():
        for tok, w in vec.items():
            postings[tok].append((uid, w))
    sims: dict[str, Counter] = defaultdict(Counter)
    for plist in postings.values():
        for i, (a, wa) in enumerate(plist):
            for b, wb in plist[i + 1 :]:
                sims[a][b] += wa * wb
                sims[b][a] += wa * wb
    out: dict[tuple[str, str], float] = {}
    for a, row in sims.items():
        for b, sim in row.most_common(LEXICAL_TOP_K):
            if sim < LEXICAL_MIN_SIM:
                break
            key = (a, b) if a < b else (b, a)
            out[key] = max(out.get(key, 0.0), cfg.lexical_weight * sim)
    return out


def _adjacency_edges(unit_nodes: list[Node], cfg: Config) -> dict[tuple[str, str], float]:
    by_module: dict[str, list[Node]] = defaultdict(list)
    for u in unit_nodes:
        by_module[u.module].append(u)
    out: dict[tuple[str, str], float] = {}
    for members in by_module.values():
        members.sort(key=lambda n: n.line)
        for a, b in zip(members, members[1:], strict=False):
            if a.extra.get("section", -1) != b.extra.get("section", -1):
                continue
            key = (a.id, b.id) if a.id < b.id else (b.id, a.id)
            out[key] = cfg.adjacency_weight
    return out


def _merge_small(g: nx.Graph, communities: list[set[str]], graph: Graph, min_size: int) -> list[set[str]]:
    comms = [set(c) for c in communities if c]
    changed = True
    while changed:
        changed = False
        comms.sort(key=len)
        owner = {n: i for i, c in enumerate(comms) for n in c}
        for i, comm in enumerate(comms):
            if not comm or len(comm) >= min_size or len(comms) <= 1:
                continue
            scores: Counter = Counter()
            for n in comm:
                for nb, data in g[n].items():
                    j = owner.get(nb, i)
                    if j != i:
                        scores[j] += data.get("weight", 1.0)
            if not scores:
                modules = Counter(graph.nodes[n].module for n in comm)
                for j, other in enumerate(comms):
                    if j != i and other:
                        overlap = sum(1 for m in other if graph.nodes[m].module in modules)
                        if overlap:
                            scores[j] += overlap
            if scores:
                target = scores.most_common(1)[0][0]
                comms[target] |= comm
                comms[i] = set()
                changed = True
                break
        comms = [c for c in comms if c]
    return comms


def unit_dependencies(graph: Graph, units: set[str]) -> tuple[dict[str, set[str]], dict[str, set[str]]]:
    """Directed unit-level dependencies (deps[u] = units u uses; users[u] = units using u)."""
    deps: dict[str, set[str]] = defaultdict(set)
    users: dict[str, set[str]] = defaultdict(set)
    for e in graph.edges.values():
        if e.type not in DEPENDENCY_EDGES:
            continue
        s, t = unit_id(graph, e.source), unit_id(graph, e.target)
        if s != t and s in units and t in units:
            deps[s].add(t)
            users[t].add(s)
    return deps, users


def _shared_kernel(graph: Graph, owner: dict[str, int], domain_of: dict[int, int], units: set[str]) -> set[str]:
    """Units used across several contexts spanning more than one domain (e.g. app instances, config),
    plus the bootstrap code around them."""
    if len(set(owner.values())) < 3:
        return set()
    deps, users = unit_dependencies(graph, units)
    kernel: set[str] = set()
    for u in sorted(units):
        if graph.nodes[u].entrypoint:
            continue
        dependents = users.get(u, set())
        if not dependents:
            continue
        mine = owner.get(u)
        others = {owner[d] for d in dependents if d in owner and owner[d] != mine}
        own_share = sum(1 for d in dependents if owner.get(d) == mine) / len(dependents)
        spread = {domain_of.get(c, c) for c in others | ({mine} if mine is not None else set())}
        if len(spread) < 2 and len(set(domain_of.values())) > 1:
            continue  # shared only inside one domain: stays in that domain
        if len(others) >= 3 or (len(others) >= 2 and own_share < 0.34):
            kernel.add(u)
    if not kernel:
        return kernel
    kernel_modules = {graph.nodes[u].module for u in kernel}
    changed = True
    while changed:
        changed = False
        for u in sorted(units - kernel):
            if graph.nodes[u].module not in kernel_modules:
                continue
            dependents = users.get(u, set())
            uses = deps.get(u, set())
            only_feeds_kernel = bool(dependents) and dependents <= kernel
            bootstrap = not dependents and bool(uses) and uses <= kernel
            if only_feeds_kernel or bootstrap:
                kernel.add(u)
                changed = True
    return kernel


def _group_communities(g: nx.Graph, comms: list[set[str]], seed: int) -> list[int]:
    """Group contexts into domains (Louvain over the context graph). Returns domain index per community."""
    if len(comms) <= DOMAIN_THRESHOLD:
        return list(range(len(comms)))
    owner = {u: i for i, c in enumerate(comms) for u in c}
    cg = nx.Graph()
    cg.add_nodes_from(range(len(comms)))
    for a, b, data in g.edges(data=True):
        i, j = owner.get(a), owner.get(b)
        if i is None or j is None or i == j:
            continue
        w = data.get("weight", 1.0)
        if cg.has_edge(i, j):
            cg[i][j]["weight"] += w
        else:
            cg.add_edge(i, j, weight=w)
    if not cg.size():
        return list(range(len(comms)))
    groups = nx.community.louvain_communities(cg, weight="weight", seed=seed)
    result = [0] * len(comms)
    for d, grp in enumerate(sorted(groups, key=lambda grp: min(grp))):
        for i in grp:
            result[i] = d
    return result


def _token_scores(graph: Graph, comm: set[str], bags: dict[str, Counter], exclude: set[str]) -> Counter:
    sc: Counter = Counter()
    for uid in comm:
        weight = math.sqrt(max(graph.nodes[uid].loc, 1))
        for tok, tf in bags.get(uid, {}).items():
            if tok not in exclude:
                sc[tok] += tf * weight
    return sc


def _name_contexts(
    graph: Graph,
    comms: list[set[str]],
    bags: dict[str, Counter],
    exclude: set[str] | None = None,
    used: set[str] | None = None,
    prefix: str = "",
) -> list[tuple[str, str, list[str]]]:
    exclude = exclude or set()
    used = used if used is not None else set()
    scores = [_token_scores(graph, comm, bags, exclude) for comm in comms]
    cf: Counter = Counter()
    for sc in scores:
        cf.update(sc.keys())
    total = len(comms)
    names: list[tuple[str, str, list[str]]] = []
    for idx, sc in enumerate(scores):
        ranked = sorted(
            ((tok, v * math.log(1 + total / cf[tok])) for tok, v in sc.items()),
            key=lambda kv: (-kv[1], kv[0]),
        )
        top = [t for t, _ in ranked[:6]]
        picked: list[str] = []
        if ranked:
            picked.append(ranked[0][0])
            for tok, val in ranked[1:4]:
                if val >= ranked[0][1] * 0.35 and tok not in picked[0] and picked[0] not in tok:
                    picked.append(tok)
                    break
        if not picked:
            picked = [f"context{idx + 1}"]
        label = " ".join(p.capitalize() for p in picked)
        slug = "-".join(([prefix] if prefix else []) + picked)
        base, n = slug, 2
        while slug in used:
            extra = next((t for t in top if t not in picked and t not in slug), None)
            slug = f"{base}-{extra}" if extra else f"{base}-{n}"
            if extra:
                label = f"{label} {extra.capitalize()}"
            n += 1
        used.add(slug)
        names.append((slug, label, top))
    return names


def detect_contexts(graph: Graph, cfg: Config) -> dict:
    unit_nodes = sorted(units_of(graph), key=lambda n: n.id)
    ids = {u.id for u in unit_nodes}
    bags = {u.id: _unit_tokens(graph, u) for u in unit_nodes}

    structural = _structural_edges(graph, ids, cfg)
    strength: Counter = Counter()
    for (a, b), w in structural.items():
        strength[a] += w
        strength[b] += w
    weights: dict[tuple[str, str], float] = defaultdict(float)
    for key, w in structural.items():
        weights[key] += w
    for (a, b), w in _lexical_edges(bags, cfg).items():
        # lexical similarity mostly attaches units with weak structural ties
        weights[(a, b)] += w / (1 + min(strength[a], strength[b]))
    for key, w in _adjacency_edges(unit_nodes, cfg).items():
        weights[key] += w

    g = nx.Graph()
    g.add_nodes_from(sorted(ids))
    for (a, b), w in sorted(weights.items()):
        if w > 0:
            g.add_edge(a, b, weight=w)
    if g.number_of_nodes() == 0:
        return {"contexts": [], "domains": [], "coupling": [], "modularity": 0.0, "unit_graph": {}}

    comms = nx.community.louvain_communities(g, weight="weight", resolution=cfg.resolution, seed=cfg.seed)
    comms = _merge_small(g, [set(c) for c in comms], graph, cfg.min_context_size)

    # shared kernel: units used across several domains (or contexts in small repos)
    g_struct = nx.Graph()
    g_struct.add_nodes_from(sorted(ids))
    for (a, b), w in sorted(structural.items()):
        g_struct.add_edge(a, b, weight=w)
    group = _group_communities(g_struct, comms, cfg.seed)
    owner = {u: i for i, c in enumerate(comms) for u in c}
    kernel = _shared_kernel(graph, owner, dict(enumerate(group)), ids)

    # user pins override automatic assignment
    pinned: dict[str, set[str]] = {}
    for label, patterns in cfg.pins.items():
        members = {u for u in ids if any(fnmatch.fnmatch(u, p) for p in patterns)}
        if members:
            pinned[label] = members
            kernel -= members
    taken = kernel.union(*pinned.values()) if pinned else set(kernel)
    comms = [c - taken for c in comms]
    comms = _merge_small(g, [c for c in comms if c], graph, cfg.min_context_size)
    comms.sort(key=lambda c: (-sum(graph.nodes[u].loc for u in c), min(c)))
    group = _group_communities(g_struct, comms, cfg.seed)

    # naming: globally first, then relative to siblings inside multi-context domains
    used: set[str] = set()
    names = _name_contexts(graph, comms, bags, used=used)
    contexts: list[dict] = []
    for comm, (slug, label, top) in zip(comms, names, strict=True):
        contexts.append({"id": slug, "label": label, "tokens": top, "units": sorted(comm), "kind": "domain"})
    domains = _build_domains(graph, contexts, comms, group, bags)

    for label, members in pinned.items():
        slug = "-".join(tokens(label, keep_stopwords=True)) or label.lower()
        contexts.append(
            {"id": slug, "label": label, "tokens": tokens(label), "units": sorted(members), "kind": "pinned"}
        )
        domains.append({"id": "d-" + slug, "label": label, "contexts": [slug]})
        contexts[-1]["domain"] = "d-" + slug
    if kernel:
        contexts.append(
            {
                "id": KERNEL_ID,
                "label": "Shared Kernel",
                "tokens": [],
                "units": sorted(kernel),
                "kind": "kernel",
                "domain": "d-" + KERNEL_ID,
            }
        )
        domains.append({"id": "d-" + KERNEL_ID, "label": "Shared Kernel", "contexts": [KERNEL_ID]})
    for ctx in contexts:
        new_label = cfg.renames.get(ctx["id"]) or cfg.renames.get(ctx["label"])
        if new_label:
            ctx["label"] = new_label

    partition = [set(c["units"]) for c in contexts]
    modularity = nx.community.modularity(g, partition, weight="weight") if g.size() else 0.0
    _assign(graph, contexts)
    for i, ctx in enumerate(contexts):
        ctx["color"] = i
    return {
        "contexts": contexts,
        "domains": domains,
        "coupling": _coupling(graph),
        "modularity": round(modularity, 4),
        "unit_graph": {"nodes": g.number_of_nodes(), "edges": g.number_of_edges()},
    }


def _build_domains(
    graph: Graph, contexts: list[dict], comms: list[set[str]], group: list[int], bags: dict[str, Counter]
) -> list[dict]:
    members: dict[int, list[int]] = defaultdict(list)
    for i, d in enumerate(group):
        members[d].append(i)
    used = {c["id"] for c in contexts}
    domains: list[dict] = []
    for d in sorted(members, key=lambda d: -sum(graph.nodes[u].loc for i in members[d] for u in comms[i])):
        idxs = members[d]
        if len(idxs) == 1:
            ctx = contexts[idxs[0]]
            ctx["domain"] = "d-" + ctx["id"]
            domains.append({"id": ctx["domain"], "label": ctx["label"], "contexts": [ctx["id"]]})
            continue
        merged = set().union(*(comms[i] for i in idxs))
        sc = _token_scores(graph, merged, bags, set())
        presence: Counter = Counter()
        for i in idxs:
            presence.update(contexts[i]["tokens"][:4])
        candidates = [t for t, _ in sc.most_common(12) if presence[t] >= max(2, len(idxs) // 2)]
        domain_tokens = candidates[:1] or [contexts[idxs[0]]["tokens"][0] if contexts[idxs[0]]["tokens"] else "domain"]
        dslug = "-".join(domain_tokens)
        dlabel = " ".join(t.capitalize() for t in domain_tokens)
        for i in idxs:
            used.discard(contexts[i]["id"])
        renamed = _name_contexts(
            graph, [comms[i] for i in idxs], bags, exclude=set(domain_tokens), used=used, prefix=dslug
        )
        did = "d-" + dslug
        while any(dm["id"] == did for dm in domains):
            did += "-x"
        for i, (slug, label, top) in zip(idxs, renamed, strict=True):
            contexts[i].update({"id": slug, "label": label, "tokens": top, "domain": did})
        domains.append({"id": did, "label": dlabel, "contexts": [contexts[i]["id"] for i in idxs]})
    return domains


def _assign(graph: Graph, contexts: list[dict]) -> None:
    owner = {u: c["id"] for c in contexts for u in c["units"]}
    for node in graph.nodes.values():
        node.context = ""
    for node in graph.symbols(include_tests=False):
        uid = unit_id(graph, node.id)
        if uid in owner:
            node.context = owner[uid]

    composition: dict[str, Counter] = defaultdict(Counter)
    for node in graph.symbols(include_tests=False):
        if node.context and node.kind != "method":
            composition[node.module][node.context] += max(node.loc, 1)
    for mod in graph.modules(include_tests=False):
        comp = composition.get(mod.id)
        if comp:
            mod.context = comp.most_common(1)[0][0]
            mod.extra["composition"] = dict(comp.most_common())
    # replicable variables (loggers) follow their module
    for node in graph.symbols(include_tests=False):
        if not node.context:
            parent = graph.nodes.get(node.module)
            node.context = parent.context if parent else ""

    # tests follow the contexts they exercise
    test_scores: dict[str, Counter] = defaultdict(Counter)
    for e in graph.edges.values():
        if e.type != "tests":
            continue
        target, source = graph.nodes.get(e.target), graph.nodes.get(e.source)
        if target is None or source is None or not target.context:
            continue
        test_scores[source.id][target.context] += e.count
        test_scores[source.module][target.context] += e.count
    for node_id, scores in test_scores.items():
        node = graph.nodes[node_id]
        node.context = scores.most_common(1)[0][0]
        if node.kind == "module":
            node.extra["tested_contexts"] = dict(scores.most_common())

    by_ctx: dict[str, list[Node]] = defaultdict(list)
    for n in graph.symbols(include_tests=False):
        by_ctx[n.context].append(n)
    for ctx in contexts:
        members = by_ctx.get(ctx["id"], [])
        modules: Counter = Counter()
        for n in members:
            if n.kind != "method":
                modules[n.module] += max(n.loc, 1)
        ctx["loc"] = sum(n.loc for n in members if n.kind != "method")
        ctx["symbols"] = len(members)
        ctx["modules"] = dict(modules.most_common())
        ctx["entrypoints"] = sorted(n.id for n in members if n.entrypoint)
        ctx["tests"] = sorted(
            m.id for m in graph.modules() if m.is_test and m.extra.get("tested_contexts", {}).get(ctx["id"])
        )
        ctx["home_module"] = modules.most_common(1)[0][0] if modules else ""


def context_pairs(graph: Graph) -> dict[tuple[str, str], dict]:
    pairs: dict[tuple[str, str], dict] = {}
    for e in graph.edges.values():
        if e.type not in DEPENDENCY_EDGES:
            continue
        s, t = graph.nodes.get(e.source), graph.nodes.get(e.target)
        if not s or not t or s.is_test or t.is_test or not s.context or not t.context or s.context == t.context:
            continue
        rec = pairs.setdefault((s.context, t.context), {"edges": 0, "weight": 0, "types": Counter()})
        rec["edges"] += 1
        rec["weight"] += e.count
        rec["types"][e.type] += 1
    return pairs


def _coupling(graph: Graph) -> list[dict]:
    return [
        {"source": s, "target": t, "edges": r["edges"], "weight": r["weight"], "types": dict(r["types"])}
        for (s, t), r in sorted(context_pairs(graph).items())
    ]
