#!/usr/bin/env python3
"""Validate a paper knowledge graph before it is delivered.

Hard checks (exit 1):
  * schema: every node has id/type/label/evidence; every edge has
    id/type/subject/object/evidence;
  * referential integrity: edge endpoints exist, no self-loops, no duplicate
    node ids or edge ids;
  * evidence: each node and edge evidence cites an existing block on its stated
    page, and the quote is a real substring of that block (whitespace-, ligature-
    and dash-insensitive) — this is what makes "回得去" checkable;
  * relation type is in the declared vocabulary and direction is legal
    (symmetric relations must not be duplicated in reverse; asymmetric ones must
    not have both directions asserted for the same pair);
  * alias hygiene: no two nodes share a normalized label (duplicate), and no
    node's alias equals another node's label (wrong merge);
  * queries: at least 3 queries, each answer referring to existing node ids,
    each answer backed by an edge or evidence (so "查得到" is demonstrated).

Soft checks (reported):
  * isolated nodes (no incident edge) — usually candidates that were never used;
  * relation asserted with only "co-occurrence" strength evidence;
  * candidate entities from the seed that never became nodes.

Usage:
  python graph_check.py --graph graph.json --seed graph_seed.json \
      --parse parse.json --report graph_report.json [--min-queries 3]
"""
from __future__ import annotations

import argparse
import json
import re

LIGATURE = re.compile(r"(?<=[A-Za-z])\s(fi|fl|ffi|ffl|ff)\s(?=[A-Za-z])")
NODE_TYPES = {"paper", "method", "dataset", "metric", "task", "finding",
              "limitation", "cited_work", "author", "concept"}


def clean_key(text):
    t = LIGATURE.sub(lambda m: m.group(1), text or "")
    t = t.replace("\u2212", "-").replace("\u2013", "-").replace("\u2014", "-")
    t = re.sub(r"[\u2018\u2019]", "'", t)
    t = re.sub(r"[\u201c\u201d]", '"', t)
    return re.sub(r"\s+", " ", t).strip().lower()


def norm_label(text):
    t = clean_key(text)
    return re.sub(r"[^0-9a-z\u4e00-\u9fff ]", "", t).strip()


def load(path):
    with open(path, encoding="utf-8-sig") as f:
        return json.load(f)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--graph", required=True)
    ap.add_argument("--seed", required=True)
    ap.add_argument("--parse", required=True)
    ap.add_argument("--report", required=True)
    ap.add_argument("--min-queries", type=int, default=3)
    args = ap.parse_args()

    graph = load(args.graph)
    seed = load(args.seed)
    parse = load(args.parse)

    block_text, block_page = {}, {}
    for page in parse.get("pages", []):
        for b in page.get("blocks", []):
            block_text[b["id"]] = clean_key(b.get("text") or "")
            block_page[b["id"]] = page["page"]

    vocab = {r["type"]: r for r in seed.get("relation_vocabulary", [])}
    nodes = graph.get("nodes") or []
    edges = graph.get("edges") or []
    queries = graph.get("queries") or []

    hard, soft = [], []

    # ---- schema ----------------------------------------------------------
    node_ids = {}
    schema_bad = []
    for n in nodes:
        missing = [k for k in ("id", "type", "label", "evidence") if not n.get(k)]
        if missing:
            schema_bad.append({"node": n.get("id") or n.get("label"), "missing": missing})
            continue
        if n["type"] not in NODE_TYPES:
            schema_bad.append({"node": n["id"], "bad_type": n["type"], "allowed": sorted(NODE_TYPES)})
        node_ids[n["id"]] = n
    if schema_bad:
        hard.append({"check": "node_schema", "count": len(schema_bad), "items": schema_bad[:20]})

    dup_ids = [i for i in {n.get("id") for n in nodes} if i and sum(
        1 for n in nodes if n.get("id") == i) > 1]
    if dup_ids:
        hard.append({"check": "duplicate_node_id", "ids": dup_ids[:20]})

    edge_ids = {}
    edge_bad = []
    for e in edges:
        missing = [k for k in ("id", "type", "subject", "object", "evidence") if not e.get(k)]
        if missing:
            edge_bad.append({"edge": e.get("id"), "missing": missing})
            continue
        if e["type"] not in vocab:
            edge_bad.append({"edge": e["id"], "bad_type": e["type"],
                             "allowed": sorted(vocab)})
        edge_ids[e["id"]] = e
    if edge_bad:
        hard.append({"check": "edge_schema", "count": len(edge_bad), "items": edge_bad[:20]})

    # ---- referential integrity -------------------------------------------
    dangling, selfloop = [], []
    for e in edges:
        if e.get("subject") not in node_ids or e.get("object") not in node_ids:
            dangling.append({"edge": e.get("id"), "subject": e.get("subject"),
                             "object": e.get("object")})
        if e.get("subject") == e.get("object"):
            selfloop.append(e.get("id"))
    if dangling:
        hard.append({"check": "dangling_edge_endpoint", "count": len(dangling),
                     "items": dangling[:20],
                     "detail": "edge points at a node id that does not exist"})
    if selfloop:
        hard.append({"check": "self_loop", "ids": selfloop[:20]})

    # ---- evidence anchors ------------------------------------------------
    bad_ev = []
    checked = 0
    for holder, kind in [(n, "node") for n in nodes] + [(e, "edge") for e in edges]:
        for ev in holder.get("evidence") or []:
            checked += 1
            bid, page, quote = ev.get("block"), ev.get("page"), ev.get("quote") or ""
            if bid not in block_text:
                bad_ev.append({"kind": kind, "id": holder.get("id"), "why": "block_missing",
                               "block": bid})
                continue
            if page is not None and int(page) != block_page.get(bid):
                bad_ev.append({"kind": kind, "id": holder.get("id"), "why": "page_mismatch",
                               "declared": page, "actual": block_page.get(bid)})
            if not quote or clean_key(quote) not in block_text[bid]:
                bad_ev.append({"kind": kind, "id": holder.get("id"),
                               "why": "quote_not_in_block", "quote": quote[:100]})
    if bad_ev:
        hard.append({"check": "evidence_anchor", "count": len(bad_ev),
                     "items": bad_ev[:20],
                     "detail": "every node and edge must cite a real block and quote"})

    # ---- direction rules -------------------------------------------------
    seen_pairs = {}
    for e in edges:
        t = e.get("type")
        spec = vocab.get(t) or {}
        a, b = e.get("subject"), e.get("object")
        if spec.get("symmetric"):
            key = (t, frozenset((a, b)))
        else:
            key = (t, a, b)
        if key in seen_pairs:
            hard.append({"check": "duplicate_relation", "edge": e.get("id"),
                         "same_as": seen_pairs[key], "type": t, "pair": [a, b]})
        seen_pairs[key] = e.get("id")
        if not spec.get("symmetric"):
            rev = (t, b, a)
            if rev in seen_pairs:
                hard.append({"check": "both_directions_asserted", "edge": e.get("id"),
                             "other": seen_pairs[rev], "type": t,
                             "detail": "an asymmetric relation is asserted in both directions"})

    # ---- alias hygiene ---------------------------------------------------
    labels = {}
    for n in nodes:
        key = norm_label(n.get("label", ""))
        if not key:
            continue
        if key in labels and labels[key] != n.get("id"):
            hard.append({"check": "duplicate_label", "label": n.get("label"),
                         "nodes": [labels[key], n.get("id")],
                         "detail": "two nodes carry the same normalized label"})
        labels[key] = n.get("id")
    for n in nodes:
        for a in n.get("aliases") or []:
            key = norm_label(a)
            if key in labels and labels[key] != n.get("id"):
                hard.append({"check": "alias_collides_with_other_node",
                             "node": n.get("id"), "alias": a,
                             "other_node": labels[key],
                             "detail": "an alias equals another node's label: merge or rename"})

    # ---- queries ---------------------------------------------------------
    if len(queries) < args.min_queries:
        hard.append({"check": "too_few_queries", "found": len(queries),
                     "required": args.min_queries})
    bad_q = []
    for q in queries:
        ans = q.get("answer_nodes") or []
        if not ans:
            bad_q.append({"query": q.get("question"), "why": "no answer_nodes"})
            continue
        unknown = [a for a in ans if a not in node_ids]
        if unknown:
            bad_q.append({"query": q.get("question"), "why": "unknown node ids", "ids": unknown[:10]})
        supported = bool(q.get("supporting_edges")) or any(
            node_ids[a].get("evidence") for a in ans if a in node_ids)
        if not supported:
            bad_q.append({"query": q.get("question"), "why": "no supporting edge or evidence"})
    if bad_q:
        hard.append({"check": "query_unbacked", "count": len(bad_q), "items": bad_q[:10],
                     "detail": "a query answer must point at real nodes with support"})

    # ---- soft ------------------------------------------------------------
    degree = {i: 0 for i in node_ids}
    for e in edges:
        if e.get("subject") in degree:
            degree[e["subject"]] += 1
        if e.get("object") in degree:
            degree[e["object"]] += 1
    isolated = [i for i, d in degree.items() if d == 0]
    if isolated:
        soft.append({"check": "isolated_nodes", "count": len(isolated),
                     "ids": isolated[:20],
                     "detail": "nodes with no relation; drop them or justify"})
    weak = [e.get("id") for e in edges
            if (e.get("evidence_strength") or "direct") == "cooccurrence"]
    if weak:
        soft.append({"check": "cooccurrence_evidence", "count": len(weak), "ids": weak[:20],
                     "detail": "relation rests on co-occurrence only, not on a claim"})
    used = {n.get("label", "").lower() for n in nodes}
    unused = [c["label"] for c in seed.get("candidates", [])
              if c["label"].lower() not in used]
    if unused:
        soft.append({"check": "seed_candidates_unused", "count": len(unused),
                     "labels": unused[:20]})

    status = "failed" if hard else "ok"
    report = {
        "status": status,
        "nodes": len(nodes),
        "edges": len(edges),
        "queries": len(queries),
        "evidence_anchors": checked,
        "evidence_verified": checked - len(bad_ev),
        "node_types": {t: sum(1 for n in nodes if n.get("type") == t)
                       for t in sorted({n.get("type") for n in nodes if n.get("type")})},
        "relation_types": {t: sum(1 for e in edges if e.get("type") == t)
                           for t in sorted({e.get("type") for e in edges if e.get("type")})},
        "hard_issues": hard,
        "soft_issues": soft,
        "checks_run": ["node_schema", "edge_schema", "referential_integrity",
                       "evidence_anchor", "relation_direction", "alias_hygiene",
                       "query_support"],
    }
    with open(args.report, "w", encoding="utf-8", newline="\n") as f:
        json.dump(report, f, ensure_ascii=False, indent=1)
    print(f"status={status} nodes={len(nodes)} edges={len(edges)} queries={len(queries)} "
          f"anchors={report['evidence_verified']}/{checked}")
    for h in hard:
        print(f"HARD {h['check']}: {h.get('count', h.get('found', h.get('ids', h.get('label', ''))))}")
    for s in soft:
        print(f"SOFT {s['check']}: {s.get('count', '')}")
    print(f"report -> {args.report}")
    return 1 if hard else 0


if __name__ == "__main__":
    raise SystemExit(main())
