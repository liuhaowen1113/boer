#!/usr/bin/env python3
"""Adapt document.json (word-level structure rebuild) to the parse.json shape
used by the downstream skills (translation, notes, graph, nanopublication).

The downstream scripts only need pages[].blocks / reading_order / sections /
tables / meta, so they keep working unchanged, but now on correctly ordered,
column-split text instead of merged pseudo-lines.

Type mapping:
  paragraph/reference -> body (reference blocks keep type "reference" too)
  heading             -> heading (with level/number/title)
  equation            -> math
  figure_caption      -> caption
  table_caption       -> caption (table id attached)
  table_row           -> skipped here (carried in tables[] instead)
  header/footer       -> header/footer
  footnote            -> footnote

Usage:
  python structure_to_parse.py --doc document.json --out parse.json
"""
from __future__ import annotations

import argparse
import json


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--doc", required=True)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    with open(args.doc, encoding="utf-8-sig") as f:
        doc = json.load(f)

    pages = {}
    for p in doc.get("layout_stats", {}).get("pages", []):
        pages[p["page"]] = {"page": p["page"], "columns": p["columns"],
                            "width": p.get("width"), "height": p.get("height"),
                            "blocks": [], "reading_order": [], "unreadable": []}
    for el in doc["elements"]:
        pages.setdefault(el["page"], {"page": el["page"], "columns": 1,
                                      "blocks": [], "reading_order": [], "unreadable": []})

    type_map = {"paragraph": "body", "reference": "reference", "heading": "heading",
                "equation": "math", "figure_caption": "caption",
                "table_caption": "caption", "header": "header",
                "footer": "footer", "footnote": "footnote"}

    for el in doc["elements"]:
        if el["type"] == "table_row":
            continue
        page = pages[el["page"]]
        b = {"id": el["id"], "bbox": el["bbox"], "text": el.get("text", ""),
             "type": type_map.get(el["type"], "body"),
             "size": el.get("font_size")}
        if el["type"] == "heading":
            b["level"] = el.get("level")
            b["number"] = el.get("number")
        if el.get("table"):
            b["table"] = el["table"]
        page["blocks"].append(b)
        page["reading_order"].append(el["id"])

    tables = []
    for t in doc.get("tables", []):
        rows = t["rows"]
        tables.append({"id": t["id"], "page": t["page"],
                       "bbox": next((c["bbox"] for c in t["cells"]), [0, 0, 0, 0]),
                       "caption": t["caption"],
                       "header": rows[0] if rows else [],
                       "rows": rows[1:] if len(rows) > 1 else [],
                       "cells": t["cells"], "ragged": t["ragged"]})

    out = {
        "meta": {"file": doc["meta"].get("file"),
                 "pages": doc["meta"].get("pages"),
                 "backend": (doc["meta"].get("backend") or "") + "+structure",
                 "has_text_layer": doc["meta"].get("has_text_layer", True),
                 "encrypted": doc["meta"].get("encrypted", False),
                 "body_line_height": doc["meta"].get("body_line_height"),
                 "dehyphenations": doc["meta"].get("dehyphenations", 0)},
        "pages": [pages[k] for k in sorted(pages)],
        "sections": doc.get("sections", []),
        "tables": tables,
        "document_meta": doc.get("document_meta", {}),
        "equations": doc.get("equations", []),
        "gaps": doc.get("gaps", []),
        "status": doc.get("status", "ok"),
        "warnings": [],
    }
    with open(args.out, "w", encoding="utf-8", newline="\n") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    nblocks = sum(len(p["blocks"]) for p in out["pages"])
    print(f"parse.json adapted: {nblocks} blocks, {len(out['tables'])} tables, "
          f"{len(out['sections'])} sections -> {args.out}")


if __name__ == "__main__":
    main()
