#!/usr/bin/env python3
"""Export the validated knowledge graph in reusable forms.

Outputs (default /app/output):
  graph.json      canonical graph (nodes/edges/queries/metadata)
  graph.mmd       Mermaid diagram, renders on GitHub without extra tooling
  nodes.csv       one row per node, with its evidence anchor
  edges.csv       one row per edge, with its evidence anchor
  queries.md      the queries, their answer subgraph and the supporting evidence
  result_skeleton.json  result/evidence prefilled for result.json

Usage:
  python graph_export.py --graph graph.json --seed graph_seed.json \
      --report graph_report.json --outdir /app/output [--title "..."]
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import re

ID_SAFE = re.compile(r"[^A-Za-z0-9_]")


def load(path):
    with open(path, encoding="utf-8-sig") as f:
        return json.load(f)


def mmd_id(name):
    return "n_" + ID_SAFE.sub("_", name)[:40]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--graph", required=True)
    ap.add_argument("--seed", required=True)
    ap.add_argument("--report", required=True)
    ap.add_argument("--outdir", required=True)
    ap.add_argument("--title", default="")
    args = ap.parse_args()

    graph = load(args.graph)
    seed = load(args.seed)
    report = load(args.report)
    os.makedirs(args.outdir, exist_ok=True)
    title = args.title or (seed.get("metadata", {}).get("title") or "Paper Knowledge Graph")[:120]

    with open(os.path.join(args.outdir, "graph.json"), "w",
              encoding="utf-8", newline="\n") as f:
        json.dump({"metadata": seed.get("metadata", {}),
                   "nodes": graph.get("nodes", []),
                   "edges": graph.get("edges", []),
                   "queries": graph.get("queries", []),
                   "audit": {"status": report["status"],
                             "evidence_verified": report["evidence_verified"],
                             "evidence_anchors": report["evidence_anchors"]}},
                  f, ensure_ascii=False, indent=1)

    # ---- mermaid -----------------------------------------------------------
    lines = ["```mermaid", "graph LR"]
    ids = {}
    for i, n in enumerate(graph.get("nodes", []), start=1):
        nid = f"n{i}"
        ids[n.get("id")] = nid
        label = (n.get("label") or "").replace('"', "'")
        lines.append(f'  {nid}["{label}<br/><i>{n.get("type")}</i>"]')
    for e in graph.get("edges", []):
        s, o = ids.get(e.get("subject")), ids.get(e.get("object"))
        if s and o:
            lines.append(f'  {s} -->|{e.get("type")}| {o}')
    lines.append("```")
    with open(os.path.join(args.outdir, "graph.mmd"), "w",
              encoding="utf-8", newline="\n") as f:
        f.write("\n".join(lines) + "\n")

    # ---- csv ---------------------------------------------------------------
    with open(os.path.join(args.outdir, "nodes.csv"), "w",
              encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["id", "type", "label", "aliases", "page", "block", "quote"])
        for n in graph.get("nodes", []):
            ev = (n.get("evidence") or [{}])[0]
            w.writerow([n.get("id"), n.get("type"), n.get("label"),
                        ";".join(n.get("aliases") or []),
                        ev.get("page", ""), ev.get("block", ""),
                        (ev.get("quote") or "")[:200]])
    with open(os.path.join(args.outdir, "edges.csv"), "w",
              encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["id", "type", "subject", "object", "page", "block", "quote", "strength"])
        for e in graph.get("edges", []):
            ev = (e.get("evidence") or [{}])[0]
            w.writerow([e.get("id"), e.get("type"), e.get("subject"), e.get("object"),
                        ev.get("page", ""), ev.get("block", ""),
                        (ev.get("quote") or "")[:200], e.get("evidence_strength", "direct")])

    # ---- queries.md --------------------------------------------------------
    md = [f"# {title}", "", "## 查询与支撑证据", ""]
    by_id = {n.get("id"): n for n in graph.get("nodes", [])}
    for q in graph.get("queries", []):
        md.append(f"### {q.get('question','')}")
        md.append("")
        if q.get("answer_text"):
            md.append(q["answer_text"])
            md.append("")
        for nid in q.get("answer_nodes") or []:
            n = by_id.get(nid) or {}
            md.append(f"- 节点 `{nid}`：{n.get('label','')}（{n.get('type','')}）")
        for eid in q.get("supporting_edges") or []:
            e = next((x for x in graph.get("edges", []) if x.get("id") == eid), {})
            ev = (e.get("evidence") or [{}])[0]
            md.append(f"- 支撑边 `{eid}` {e.get('subject')} --{e.get('type')}--> "
                      f"{e.get('object')}（p.{ev.get('page','?')} {ev.get('block','')}）")
        if q.get("undetermined"):
            md.append(f"- 无法确定：{q['undetermined']}")
        md.append("")
    with open(os.path.join(args.outdir, "queries.md"), "w",
              encoding="utf-8", newline="\n") as f:
        f.write("\n".join(md))

    # ---- result skeleton ---------------------------------------------------
    evidence = []
    for n in graph.get("nodes", []):
        for ev in n.get("evidence") or []:
            evidence.append({"ref": n.get("id"), "page": ev.get("page"),
                             "block": ev.get("block"), "quote": (ev.get("quote") or "")[:180]})
    skeleton = {
        "status": report["status"],
        "result": {
            "metadata": seed.get("metadata", {}),
            "node_count": report["nodes"],
            "edge_count": report["edges"],
            "query_count": report["queries"],
            "audit": {"status": report["status"],
                      "evidence_verified": report["evidence_verified"],
                      "evidence_anchors": report["evidence_anchors"]},
            "files": {k: os.path.join(args.outdir, v) for k, v in {
                "graph_json": "graph.json", "mermaid": "graph.mmd",
                "nodes_csv": "nodes.csv", "edges_csv": "edges.csv",
                "queries_md": "queries.md"}.items()},
        },
        "evidence": evidence,
        "open_issues": report["hard_issues"] + report["soft_issues"],
    }
    with open(os.path.join(args.outdir, "result_skeleton.json"), "w",
              encoding="utf-8", newline="\n") as f:
        json.dump(skeleton, f, ensure_ascii=False, indent=1)

    print(f"wrote graph.json, graph.mmd, nodes.csv, edges.csv, queries.md, "
          f"result_skeleton.json -> {args.outdir}")
    print(f"evidence rows: {len(evidence)}")


if __name__ == "__main__":
    main()
