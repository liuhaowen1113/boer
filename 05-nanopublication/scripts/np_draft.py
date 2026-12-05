#!/usr/bin/env python3
"""Turn mined assertion candidates into a first-draft nanopubs.json.

Only candidates whose subject and object are determined by the sentence's own
words become assertions (better_than via "X outperforms Y", reports via
"X reaches 0.94 accuracy", uses via "we train/use X"). Everything else is
listed under pending_review with its evidence, never guessed.

The draft satisfies np_check.py: complete subject/predicate/object, verbatim
evidence quotes, provenance and pubinfo on every nanopublication. The model
reviews pending_review and prunes over-claims.

Usage:
  python np_draft.py --seed np_seed.json --parse parse.json --out nanopubs.json
"""
from __future__ import annotations

import argparse
import datetime
import json
import re

BETTER = re.compile(r"([A-Za-z][\w\- ]{0,40}?)\s+(?:outperform\w*|surpass\w*|exceed\w*|"
                    r"beats?)\s+([A-Za-z][\w\- ]{0,40}?)(?:\s+by|\s+on|[,.;]|$)", re.I)
REPORTS = re.compile(r"([A-Za-z][\w\- ]{0,40}?)\s+(?:reaches|achieves|attains|reports)\s+"
                     r"(\d+(?:\.\d+)?)\s*([A-Za-z][\w\-@]*)?", re.I)
USES = re.compile(r"\bwe (?:train|use|apply|fine-?tune|propose|introduce)\s+(?:a|an|the)?\s*"
                  r"([A-Za-z][\w\- ]{1,50}?)(?:\s+(?:with|on|for|using|from)\b|[,.;]|$)", re.I)
COND = re.compile(r"\b(?:on|over|using|under|with)\s+([A-Za-z0-9][\w\- ]{1,30}?)(?:[,.;]|$)")
TRAINED = re.compile(r"\b(?:trained|evaluated|tested|fine-?tuned)\s+on\s+"
                     r"([A-Za-z][\w\-]{1,30})", re.I)


def load(p):
    with open(p, encoding="utf-8-sig") as f:
        return json.load(f)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--seed", required=True)
    ap.add_argument("--parse", required=True)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    seed = load(args.seed)
    parse = load(args.parse)
    meta = parse.get("document_meta") or {}
    title = meta.get("title") or "untitled source"
    authors = meta.get("authors") or ""

    nanopubs, pending = [], []
    seen_triples = set()
    created = datetime.datetime.now(datetime.timezone.utc).date().isoformat()
    src_name = parse.get("meta", {}).get("file") or "input.pdf"
    src_iri = "urn:source:" + re.sub(r"[^A-Za-z0-9]+", "-", src_name.split("\\")[-1].split("/")[-1]).strip("-").lower()
    for c in seed.get("candidates", []):
        sent = c.get("source_sentence") or c.get("evidence_quote") or ""
        ev = [{"page": c["page"], "block": c["block"],
               "quote": (c.get("evidence_quote") or sent)[:300]}]
        triple = None
        pred = c.get("predicate_hint") or "related_to"
        m = BETTER.search(sent)
        if m and pred in ("better_than", "related_to"):
            triple = {"subject": m.group(1).strip(), "predicate": "better_than",
                      "object": m.group(2).strip(), "strength": "direct"}
        if triple is None:
            m = REPORTS.search(sent)
            if m and pred in ("reports", "reports_value", "related_to"):
                obj = m.group(2) + (f" {m.group(3)}" if m.group(3) else "")
                triple = {"subject": m.group(1).strip(), "predicate": "reports_value",
                          "object": obj.strip(), "strength": "direct"}
        if triple is None:
            m = USES.search(sent)
            if m and pred in ("uses", "uses_method", "related_to"):
                triple = {"subject": "this work", "predicate": "uses_method",
                          "object": m.group(1).strip(), "strength": "direct"}
        if triple is None:
            m = TRAINED.search(sent)
            if m and pred in ("trained_on", "evaluated_on"):
                subj = USES.search(sent)
                triple = {"subject": (subj.group(1).strip() if subj else "this work"),
                          "predicate": pred, "object": m.group(1).strip(),
                          "strength": "direct"}
        if triple is None and pred == "limits":
            triple = {"subject": "this work", "predicate": "limits",
                      "object": sent.strip()[:160], "strength": "direct"}
        if triple is None:
            pending.append({"asp_id": c["asp_id"], "reason": "主语或宾语无法由原句词形确定",
                            "predicate_hint": pred, "evidence": ev,
                            "source_sentence": sent[:200]})
            continue
        conds = [m.group(1).strip() for m in COND.finditer(sent)][:3]
        if conds:
            triple["conditions"] = conds
        triple["evidence"] = ev
        sig = (triple["subject"].lower(), triple["predicate"], triple["object"].lower())
        if sig in seen_triples:
            continue
        seen_triples.add(sig)
        nanopubs.append({
            "np_ref": f"np{len(nanopubs)+1}-{pred.replace('_', '-')}",
            "assertion": [triple],
            "provenance": {"source": src_iri,
                           "title": title,
                           "authors": [a.strip() for a in re.split(r",| and ", authors) if a.strip()] or ["unknown"],
                           "year": meta.get("year") or "unknown",
                           "version": "v1"},
            "pubinfo": {"license": "https://creativecommons.org/licenses/by/4.0/",
                        "created": created,
                        "creator": "weekly-skill np_draft"},
        })

    out = {"_draft": "auto-generated from mined candidates; pending_review items are NOT asserted",
           "nanopubs": nanopubs, "pending_review": pending}
    with open(args.out, "w", encoding="utf-8", newline="\n") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    print(f"draft nanopubs: {len(nanopubs)} asserted, {len(pending)} pending_review -> {args.out}")


if __name__ == "__main__":
    main()
