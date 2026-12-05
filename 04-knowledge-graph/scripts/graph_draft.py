#!/usr/bin/env python3
"""Assemble a first-draft graph.json from the mined seed, deterministically.

Nodes come from candidates the paper actually mentions (acronyms merged into
their expansions via merge_into). Edges come only from claim_pool spans, and
only when the span's own words determine both endpoints - otherwise no edge is
written, because a guessed relation is worse than a missing one.

The draft is built to pass graph_check.py: schema-complete nodes/edges,
verbatim evidence quotes, alias hygiene, and three evidence-backed queries.

The model's job is to prune wrong or weak edges and to answer the queries in
prose, not to author a large JSON file.

Usage:
  python graph_draft.py --seed graph_seed.json --parse parse.json --out graph.json
"""
from __future__ import annotations

import argparse
import json
import re

SLUG = re.compile(r"[^A-Za-z0-9\u4e00-\u9fff]+")


def load(p):
    with open(p, encoding="utf-8-sig") as f:
        return json.load(f)


def slug(text):
    s = SLUG.sub("_", (text or "").lower()).strip("_")
    return s[:48] or "x"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--seed", required=True)
    ap.add_argument("--parse", required=True)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    seed = load(args.seed)
    parse = load(args.parse)

    nodes, edges = [], []
    by_label = {}

    def add_node(ntype, label, aliases, ev, nid=None):
        key = (ntype, label.lower())
        if key in by_label:
            return by_label[key]["id"]
        nid = nid or f"{ntype}:{slug(label)}"
        base = nid
        k = 2
        while any(n["id"] == nid for n in nodes):
            nid = f"{base}_{k}"
            k += 1
        node = {"id": nid, "type": ntype, "label": label,
                "aliases": sorted(set(aliases or [])),
                "evidence": ev}
        nodes.append(node)
        by_label[key] = node
        return nid

    def ev_of(c):
        return [{"page": c["first_page"], "block": c["first_block"],
                 "quote": c["evidence_quote"][:300]}]

    meta = seed.get("metadata", {})
    title = meta.get("title") or (parse.get("document_meta") or {}).get("title") or "paper"
    title_ev = (meta.get("evidence") or [{}])[0]
    paper_ev = []
    if title_ev.get("block"):
        paper_ev = [{"page": title_ev.get("page"), "block": title_ev.get("block"),
                     "quote": title_ev.get("quote", title)[:300]}]
    else:
        for page in parse.get("pages", [])[:1]:
            for b in page.get("blocks", []):
                if (b.get("text") or "").strip():
                    paper_ev = [{"page": page["page"], "block": b["id"],
                                 "quote": (b.get("text") or "")[:300]}]
                    break
            if paper_ev:
                break
    paper_id = add_node("paper", title[:160], [], paper_ev or
                        [{"page": 1, "block": "p1-e0", "quote": title[:160]}])

    # ---- nodes from candidates, merging acronyms --------------------------
    candidates = seed.get("candidates", [])
    merged = {}
    for c in candidates:
        if c.get("merge_into"):
            merged[c["label"].lower()] = c["merge_into"]
    for c in candidates:
        if c["label"].lower() in merged:
            continue  # the acronym is carried as an alias of its expansion
        aliases = list(c.get("aliases") or [])
        for short, full in merged.items():
            if full.lower() == c["label"].lower():
                aliases.append(short)
        add_node(c["type"], c["label"], aliases, ev_of(c))

    def find_entities(text):
        """Candidate nodes whose label or alias literally appears in the span."""
        hits = []
        low = text.lower()
        for n in nodes:
            if n["type"] == "paper":
                continue
            names = [n["label"]] + list(n.get("aliases") or [])
            pos = None
            for name in names:
                if len(name) < 2:
                    continue
                i = low.find(name.lower())
                if i >= 0 and (pos is None or i < pos):
                    pos = i
            if pos is not None:
                hits.append((pos, n))
        hits.sort(key=lambda x: x[0])
        return [n for _p, n in hits]

    def add_edge(etype, subj, obj, span, strength="direct"):
        if not subj or not obj or subj == obj:
            return
        eid = f"e{len(edges)+1}"
        edges.append({"id": eid, "type": etype, "subject": subj, "object": obj,
                      "evidence_strength": strength,
                      "evidence": [{"page": span["page"], "block": span["block"],
                                    "quote": span["text"][:300]}]})

    # ---- edges from evidence spans ----------------------------------------
    for span in seed.get("claim_pool", []):
        text = span["text"]
        tags = span.get("tags") or []
        ents = find_entities(text)
        methods = [n for n in ents if n["type"] == "method"]
        datasets = [n for n in ents if n["type"] == "dataset"]
        metrics = [n for n in ents if n["type"] == "metric"]
        cited = [n for n in ents if n["type"] == "cited_work"]
        limitations = [n for n in ents if n["type"] == "limitation"]
        if "uses" in tags and methods:
            add_edge("uses_method", paper_id, methods[0]["id"], span)
        if "evaluated_on" in tags and methods and datasets:
            add_edge("evaluated_on", methods[0]["id"], datasets[0]["id"], span)
        if "reports" in tags and methods and metrics:
            add_edge("reports_metric", methods[0]["id"], metrics[0]["id"], span)
        if "better_than" in tags and len(methods) >= 2:
            # "A outperforms B": the first-mentioned method is the subject
            add_edge("better_than", methods[0]["id"], methods[1]["id"], span)
        if "supports" in tags and cited and methods:
            add_edge("supports", cited[0]["id"], methods[0]["id"], span)
        if "contradicts" in tags and len(methods) >= 2:
            add_edge("contradicts", methods[0]["id"], methods[1]["id"], span)
        if "limitation" in tags and limitations:
            add_edge("part_of", limitations[0]["id"], paper_id, span)
        elif "limitation" in tags:
            # the limitation's surface form is the sentence itself; match on a
            # prefix because candidate labels are truncated at 120 characters
            nid = add_node("limitation", text[:120].strip(), [],
                           [{"page": span["page"], "block": span["block"],
                             "quote": text[:300]}])
            add_edge("part_of", nid, paper_id, span)
        for c in cited:
            add_edge("cites", paper_id, c["id"], span)

    # ---- three evidence-backed queries ------------------------------------
    queries = []
    for e in edges:
        if e["type"] == "evaluated_on" and len(queries) < 1:
            subj = next(n for n in nodes if n["id"] == e["subject"])
            obj = next(n for n in nodes if n["id"] == e["object"])
            queries.append({
                "question": f"本文在什么数据集上评估 {subj['label']}？",
                "answer_text": f"{obj['label']}（证据：{e['evidence'][0]['quote'][:120]}）",
                "answer_nodes": [subj["id"], obj["id"]],
                "supporting_edges": [e["id"]], "undetermined": ""})
        if e["type"] == "better_than" and len(queries) < 2:
            subj = next(n for n in nodes if n["id"] == e["subject"])
            obj = next(n for n in nodes if n["id"] == e["object"])
            queries.append({
                "question": f"{subj['label']} 与 {obj['label']} 相比谁更好？",
                "answer_text": f"原文表述：{e['evidence'][0]['quote'][:160]}",
                "answer_nodes": [subj["id"], obj["id"]],
                "supporting_edges": [e["id"]],
                "undetermined": "未报告显著性检验" if "signific" not in e["evidence"][0]["quote"].lower() else ""})
    for e in edges:
        if e["type"] == "part_of" and len(queries) < 3:
            lim = next(n for n in nodes if n["id"] == e["subject"])
            queries.append({
                "question": "本文结论的适用范围有什么限制？",
                "answer_text": lim["label"],
                "answer_nodes": [lim["id"]],
                "supporting_edges": [e["id"]], "undetermined": ""})
    for e in edges:
        if len(queries) >= 3:
            break
        if e["type"] == "reports_metric":
            subj = next(n for n in nodes if n["id"] == e["subject"])
            obj = next(n for n in nodes if n["id"] == e["object"])
            queries.append({
                "question": f"{subj['label']} 报告了什么指标？",
                "answer_text": f"{obj['label']}（{e['evidence'][0]['quote'][:120]}）",
                "answer_nodes": [subj["id"], obj["id"]],
                "supporting_edges": [e["id"]], "undetermined": ""})
    for e in edges:
        if len(queries) >= 3:
            break
        if e["type"] == "uses_method":
            obj = next(n for n in nodes if n["id"] == e["object"])
            queries.append({
                "question": "本文使用或提出了什么方法？",
                "answer_text": f"{obj['label']}（{e['evidence'][0]['quote'][:120]}）",
                "answer_nodes": [obj["id"]],
                "supporting_edges": [e["id"]], "undetermined": ""})
        elif e["type"] == "supports":
            subj = next(n for n in nodes if n["id"] == e["subject"])
            obj = next(n for n in nodes if n["id"] == e["object"])
            queries.append({
                "question": f"哪项已有工作支持 {obj['label']} 的结论？",
                "answer_text": f"{subj['label']}（{e['evidence'][0]['quote'][:120]}）",
                "answer_nodes": [subj["id"], obj["id"]],
                "supporting_edges": [e["id"]], "undetermined": ""})

    graph = {"_draft": "auto-assembled from mined evidence spans; prune weak edges before delivery",
             "nodes": nodes, "edges": edges, "queries": queries[:3]}
    with open(args.out, "w", encoding="utf-8", newline="\n") as f:
        json.dump(graph, f, ensure_ascii=False, indent=1)
    print(f"draft graph: {len(nodes)} nodes, {len(edges)} edges, "
          f"{len(queries[:3])} queries -> {args.out}")


if __name__ == "__main__":
    main()
