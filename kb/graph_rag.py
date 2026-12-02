"""Part 6 — GraphRAG: answer by walking the knowledge graph, not by ranking chunks.

    seeds     entities/symbols named in the question  +  pages BM25 likes best
    expand    breadth-first walk up to `hops`, skipping structural edges and hub nodes
    textualize  typed facts  "head -[REL]-> tail  (source; evidence)"  + best chunk per reached page

Global/community summaries (Edge et al., 2024) are a stretch goal; this is the *local* variant.

    python -m kb.graph_rag "Can I use the 3D view together with map mode?"
    python -m kb.graph_rag --related "map mode"
"""
from __future__ import annotations

import argparse
import re
from collections import deque
from functools import lru_cache

from . import llm
from .flat_rag import generate
from .graph_build import canon, load
from .retriever import get_retriever, tokenize

SKIP_RELATIONS = {"IN_SECTION", "NEXT", "MEMBER_OF"}   # structural: they connect everything to everything
HUB_DEGREE = 40                                        # do not expand *through* nodes busier than this
MAX_FACTS = 40
MAX_PAGES = 6
GENERIC_DF = 0.3       # a label whose every token occurs in > 30% of chunks ("nexus") is too generic to seed
BM25_WEIGHT = 3.0      # passage rank = facts citing the page + BM25_WEIGHT * (page's best BM25 / top BM25)


@lru_cache(maxsize=1)
def _chunk_df() -> dict[str, float]:
    """Fraction of chunks containing each token (from the flat retriever's BM25 index)."""
    r = get_retriever()
    n = max(1, len(r.bm25.tf))
    df: dict[str, int] = {}
    for tf in r.bm25.tf:
        for t in tf:
            df[t] = df.get(t, 0) + 1
    return {t: c / n for t, c in df.items()}


def _generic(label: str) -> bool:
    toks = tokenize(label)
    df = _chunk_df()
    return bool(toks) and min(df.get(t, 0.0) for t in toks) > GENERIC_DF


@lru_cache(maxsize=1)
def graph():
    return load()


def _label(g, n: str) -> str:
    return g.nodes[n].get("label", n)


# --------------------------------------------------------------------------- seeds
def seeds(question: str, g=None, k_pages: int = 3) -> list[str]:
    """Return seed node ids for the question, most specific first, no duplicates:
      1. every Symbol / Entity node whose canonical label occurs in the question
         (match whole words; for single-word labels require length >= 4 to avoid noise),
      2. the pages of the top-`k_pages` BM25 chunks for the question ("page:<slug>").
    """
    g = g or graph()
    # canonical labels of Symbol / Entity nodes (not pages, sections or bare objects like "Chart")
    by_label: dict[str, list[str]] = {}
    for n, d in g.nodes(data=True):
        if d.get("type") in ("Page", "Section", "Object"):
            continue
        key = canon(d.get("label", ""))
        if len(key) < 2 or (" " not in key and len(key) < 4) or _generic(key):
            continue
        by_label.setdefault(key, []).append(n)

    text = re.sub(r"\(\s*\)", "", question.lower())          # chart.layout() -> chart.layout
    text = re.sub(r"[`'\"]", "", text)
    out: list[str] = []
    for key in sorted(by_label, key=lambda k: (-len(k), k)):  # longest first: "map mode" before "map"
        m = re.search(rf"(?<![\w.]){re.escape(key)}(?![\w])", text)
        if not m:
            continue
        text = text[:m.start()] + " " * len(key) + text[m.end():]  # mask so shorter labels cannot reuse it
        out += [n for n in sorted(by_label[key]) if n not in out]

    for c in get_retriever().search(question, k_pages * 3):
        pid = f"page:{c['slug']}"
        if pid in g and pid not in out:
            out.append(pid)
            if sum(n.startswith("page:") for n in out) >= k_pages:
                break
    return out


# --------------------------------------------------------------------------- expand
def expand(g, start: list[str], hops: int = 2) -> tuple[set[str], list[tuple]]:
    """Breadth-first walk from the seeds over edges in BOTH directions (g.out_edges and
    g.in_edges), up to `hops` steps. Ignore edges whose relation is in SKIP_RELATIONS.
    A node with total degree > HUB_DEGREE may be reached but is not expanded further
    (seeds are always expanded). Returns (visited nodes, list of traversed edges as
    (u, v, data) tuples, each edge once)."""
    seed_set = {n for n in start if n in g}
    visited: set[str] = set(seed_set)
    seen_edges: set[tuple] = set()
    traversed: list[tuple] = []
    frontier = deque(seed_set)
    for _ in range(hops):
        nxt: deque = deque()
        while frontier:
            n = frontier.popleft()
            if n not in seed_set and g.degree(n) > HUB_DEGREE:
                continue                                   # hub: reached, but not walked through
            for u, v, key, d in list(g.out_edges(n, keys=True, data=True)) + \
                    list(g.in_edges(n, keys=True, data=True)):
                if d.get("relation") in SKIP_RELATIONS:
                    continue
                if (u, v, key) not in seen_edges:
                    seen_edges.add((u, v, key))
                    traversed.append((u, v, d))
                other = v if u == n else u
                if other not in visited:
                    visited.add(other)
                    nxt.append(other)
        frontier = nxt
    return visited, traversed


# --------------------------------------------------------------------------- textualize
def _edge_score(d: dict, question_tokens: set[str], g, u, v) -> float:
    """Prefer semantic (llm) edges and edges whose endpoints share words with the question."""
    words = set(tokenize(_label(g, u) + " " + _label(g, v)))
    return {"llm": 3.0, "derived": 1.0}.get(d.get("layer"), 0.5) + len(words & question_tokens)


def textualize(g, question: str, nodes: set[str], edges: list[tuple]) -> tuple[str, list[str]]:
    """Turn the subgraph into LLM context. Returns (context text, page slugs used).

    * Facts: keep llm-layer and RELATED/LINKS_TO/MENTIONS edges, rank them with _edge_score,
      keep the top MAX_FACTS, one line each:
          Chart.layout -[REQUIRES]-> chart.load   [graph-nexus-api-chart-layout] "evidence..."
      (llm edges carry an evidence quote; other edges just the source slug).
    * Passages: for the reached pages (page:<slug> nodes), rank them by how many kept facts
      cite them, keep MAX_PAGES, and add the best BM25 chunk *from that page* for the question.
      Format passages as "[slug] text" so generate() can cite them.
    """
    qtok = set(tokenize(question))
    keep = [(u, v, d) for u, v, d in edges
            if d.get("layer") == "llm" or d.get("relation") in ("RELATED", "LINKS_TO", "MENTIONS")]
    keep.sort(key=lambda e: -_edge_score(e[2], qtok, g, e[0], e[1]))   # stable: ties keep BFS order
    keep = keep[:MAX_FACTS]

    def is_page(n: str) -> bool:
        return g.nodes[n].get("type") == "Page" if n in g else False

    lines, cites = [], {}
    for u, v, d in keep:
        src = d.get("source", "")
        line = f"{_label(g, u)} -[{d['relation']}]-> {_label(g, v)}"
        if d.get("layer") == "llm":
            line += f'   [{src}] "{d.get("evidence", "")}"'
        elif src and src not in ("derived", "api"):
            line += f"   [{src}]"
        lines.append(line)
        cited = {n[5:] for n in (u, v) if is_page(n)}
        if f"page:{src}" in g:
            cited.add(src)
        for slug in cited:
            cites[slug] = cites.get(slug, 0) + 1

    # best BM25 chunk per page, used both as the passage and as a tie-breaker
    r = get_retriever()
    scores = r.bm25.scores(tokenize(question))
    best: dict[str, tuple[float, dict]] = {}
    for i, c in enumerate(r.chunks):
        if c["slug"] not in best or scores[i] > best[c["slug"]][0]:
            best[c["slug"]] = (scores[i], c)
    reached = {n[5:] for n in nodes if is_page(n)} | set(cites)
    top = max((best[s][0] for s in reached if s in best), default=0.0) or 1.0
    rank = lambda s: cites.get(s, 0) + BM25_WEIGHT * best[s][0] / top
    ranked = sorted((s for s in reached if s in best), key=lambda s: (-rank(s), s))
    pages = ranked[:MAX_PAGES]
    passages = [f"[{s}] {best[s][1]['text']}" for s in pages]

    context = "Graph facts (head -[RELATION]-> tail  [source page] \"evidence\"):\n" + "\n".join(lines)
    if passages:
        context += "\n\nPassages:\n" + "\n\n".join(passages)
    return context, pages


# --------------------------------------------------------------------------- answer
def answer(question: str, hops: int = 2, hybrid: bool = False) -> dict:
    """GraphRAG answer. hybrid=True also appends the flat-RAG top-4 chunks (graph + text)."""
    g = graph()
    start = seeds(question, g)
    nodes, edges = expand(g, start, hops)
    context, pages = textualize(g, question, nodes, edges)
    if hybrid:
        extra = [c for c in get_retriever().search(question, 4) if c["slug"] not in pages]
        context += "\n\n" + "\n\n".join(f"[{c['slug']}] {c['text']}" for c in extra)
        pages += list(dict.fromkeys(c["slug"] for c in extra))
    return {"answer": generate(question, context), "pages": pages, "seeds": start[:10],
            "subgraph": {"nodes": len(nodes), "edges": len(edges)},
            "context_tokens": llm.approx_tokens(context)}


def related(entity: str, g=None) -> list[str]:
    """Every semantic (llm-layer) edge touching an entity, for exploration in class."""
    g = g or graph()
    key = canon(entity)
    nodes = [n for n, d in g.nodes(data=True) if canon(d.get("label", "")) == key]
    out = []
    for n in nodes:
        for u, v, d in list(g.out_edges(n, data=True)) + list(g.in_edges(n, data=True)):
            if d.get("layer") == "llm":
                out.append(f"{_label(g, u)} -[{d['relation']}]-> {_label(g, v)}  [{d['source']}]")
    return sorted(set(out))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("question", nargs="*")
    ap.add_argument("--related")
    ap.add_argument("--hybrid", action="store_true")
    args = ap.parse_args()
    if args.related:
        print("\n".join(related(args.related)) or "(no semantic edges: did you build with the LLM layer?)")
    else:
        q = " ".join(args.question) or "Can I use the 3D view together with map mode?"
        out = answer(q, hybrid=args.hybrid)
        print(out["answer"], "\n\npages:", ", ".join(out["pages"]))
        print("seeds:", out["seeds"], "| subgraph:", out["subgraph"])
