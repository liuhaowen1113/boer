#!/usr/bin/env python3
"""Mine candidate entities, aliases and evidence spans from a parsed paper.

Consumes parse.json and emits graph_seed.json:

  metadata      title / authors / year / doi candidates taken from page 1 only
  candidates    entities the paper actually mentions, each with surface form,
                page, block and the sentence it came from, bucketed by type:
                method / dataset / metric / task / finding / limitation / cited_work
  aliases       acronym -> expansion pairs found by the "Full Name (ABC)" pattern,
                with the location of the defining occurrence
  claim_pool    sentence-level spans usable as edge evidence, tagged with what
                they can support (uses / evaluated_on / reports / better_than /
                supports / contradicts / limitation)
  anchor_index  block_id -> {page, chars} for the later quote check

Nothing here invents entities: every candidate carries the block it was found in,
so a node built from it can be verified.

Usage:
  python graph_build.py --parse parse.json --out graph_seed.json
"""
from __future__ import annotations

import argparse
import json
import re

LIGATURE = re.compile(r"(?<=[A-Za-z])\s(fi|fl|ffi|ffl|ff)\s(?=[A-Za-z])")
SENT = re.compile(r"(?<=[.!?。！？])\s+")
NUM_HEAD = re.compile(r"^\s*(\d+(?:\.\d+)*)\s*[.)]?\s+(\S.*)$")

# "Full Name (ABC)" or "ABC (Full Name)"
ALIAS = re.compile(r"\b([A-Z][A-Za-z0-9\-]*(?:\s+[A-Za-z][A-Za-z0-9\-]*){0,5})\s*\(([A-Z]{2,10})\)")
ALIAS_REV = re.compile(r"\b([A-Z]{2,10})\s*\(([A-Z][A-Za-z0-9\-]*(?:\s+[A-Za-z][A-Za-z0-9\-]*){1,5})\)")

DATASET = re.compile(
    r"\b(?:dataset|corpus|benchmark|training set|test set|validation set)\b", re.I)
METRIC = re.compile(
    r"\b(?:accuracy|precision|recall|F1|AUC|BLEU|ROUGE|MSE|RMSE|MAE|"
    r"perplexity|IoU|mAP|correlation|p\s*[<=>]\s*0?\.\d+)\b", re.I)
METHOD = re.compile(
    r"\b(?:we (?:train|propose|introduce|use|apply|fine-?tune)|"
    r"our (?:method|model|approach|framework|pipeline)|"
    r"based on|implemented with|optimized by)\b", re.I)
BETTER = re.compile(
    r"\b(?:outperform|better than|higher than|lower than|improv\w* over|"
    r"surpass\w*|exceed\w*|compared (?:with|to)|versus|vs\.?)\b", re.I)
SUPPORT = re.compile(r"\b(?:support\w*|consistent with|in line with|agree\w* with|confirm\w*)\b", re.I)
CONTRA = re.compile(r"\b(?:contradict\w*|inconsistent with|conflict\w*|"
                    r"opposite to|however|whereas|but)\b", re.I)
LIMIT = re.compile(r"\b(?:limitation\w*|only|remains? unclear|future work|"
                   r"cannot|do not|does not|failed to|synthetic|small sample|"
                   r"may not|might not|not transfer|generaliz\w*|"
                   r"single (?:dataset|domain|task|corpus))\b", re.I)
CITE = re.compile(r"\[([0-9]+(?:[-,–]\s*[0-9]+)*)\]")
YEAR = re.compile(r"\b(19|20)\d{2}\b")
DOI = re.compile(r"\b10\.\d{4,9}/[-._;()/:A-Za-z0-9]+\b")
# a named object: single capitalised token, acronym, or metric-with-threshold.
# Capitalisation alone is not evidence of being a research object, so every hit
# is filtered by sentence context before it becomes a candidate.
NAMED = re.compile(r"\b([A-Za-z][A-Za-z0-9\-@]{2,})\b")
ACRONYM_TOK = re.compile(r"\b([A-Z]{2,10})\b")
METRIC_TOK = re.compile(
    r"\b(nDCG@\d+|MRR@\d+|P@\d+|R@\d+|accuracy|precision|recall|F1|AUC|BLEU|"
    r"ROUGE(?:-[0-9])?|MSE|RMSE|MAE|mAP|IoU|perplexity)\b", re.I)
DATASET_PREP = re.compile(r"\b(?:on|over|using)\s+([A-Z][A-Za-z0-9\-]{2,})\b")
SENT_INITIAL_STR = {"we", "our", "the", "a", "an", "this", "prior", "dense"}
SENT_INITIAL = {"we", "our", "the", "a", "an", "this", "these", "those", "it",
                "in", "on", "prior", "dense", "distillation", "accuracy",
                "abstract", "table", "figure", "fig", "however", "because", "although"}


def normalize(text):
    return LIGATURE.sub(lambda m: m.group(1), text or "")


# words that introduce a definition rather than belong to it:
# "We evaluate a graph neural network (GNN)" -> "graph neural network"
LEADIN = {"we", "our", "the", "a", "an", "this", "that", "these", "those", "it",
          "evaluate", "evaluates", "train", "trains", "use", "uses", "using",
          "propose", "proposes", "introduce", "introduces", "apply", "applies",
          "compare", "compares", "study", "studies", "present", "presents",
          "describe", "describes", "call", "called", "term", "termed",
          "build", "built", "develop", "develops", "with", "and", "then"}


def trim_definition(phrase):
    words = (phrase or "").split()
    while words and words[0].lower() in LEADIN and len(words) > 1:
        words.pop(0)
    return " ".join(words).strip()


def sentences(text):
    for s in SENT.split(text):
        s = s.strip()
        if s:
            yield s


def build(parse):
    blocks = {}
    for page in parse.get("pages", []):
        for b in page.get("blocks", []):
            blocks[b["id"]] = (page["page"], b)

    metadata = {"title": "", "authors": "", "year": "", "doi": "", "evidence": []}
    for page in parse.get("pages", [])[:1]:
        pno = page["page"]
        order = page.get("reading_order") or [b["id"] for b in page.get("blocks", [])]
        texts = []
        for bid in order:
            rec = blocks.get(bid)
            if not rec:
                continue
            t = normalize((rec[1].get("text") or "").strip())
            if t:
                texts.append((bid, t))
        if texts:
            metadata["title"] = texts[0][1][:300]
            metadata["evidence"].append({"field": "title", "page": pno,
                                         "block": texts[0][0], "quote": texts[0][1][:200]})
        for bid, t in texts[1:4]:
            if "@" in t or re.match(r"^[A-Z]\.\s*[A-Z]?\.?\s*[A-Z][a-z]+", t) and not metadata["authors"]:
                metadata["authors"] = t[:300]
                metadata["evidence"].append({"field": "authors", "page": pno,
                                             "block": bid, "quote": t[:200]})
                break
        joined = " ".join(t for _b, t in texts)
        y = YEAR.search(joined)
        if y:
            metadata["year"] = y.group(0)
        d = DOI.search(joined)
        if d:
            metadata["doi"] = d.group(0)

    candidates = []
    aliases = []
    claim_pool = []

    def add_candidate(etype, surface, page, block, sentence, strength="direct"):
        key = (etype, surface.lower())
        for c in candidates:
            if (c["type"], c["label"].lower()) == key:
                c["occurrences"].append({"page": page, "block": block})
                return
        candidates.append({
            "type": etype, "label": surface, "aliases": [],
            "occurrences": [{"page": page, "block": block}],
            "first_page": page, "first_block": block,
            "evidence_quote": sentence[:300], "strength": strength,
        })

    for page in parse.get("pages", []):
        pno = page["page"]
        order = page.get("reading_order") or [b["id"] for b in page.get("blocks", [])]
        for bid in order:
            rec = blocks.get(bid)
            if not rec:
                continue
            b = rec[1]
            if b.get("type") not in ("body", "heading", "caption", "math"):
                continue
            text = normalize((b.get("text") or "").strip())
            if not text:
                continue
            for m in ALIAS.finditer(text):
                aliases.append({"acronym": m.group(2),
                                "expansion": trim_definition(m.group(1)),
                                "page": pno, "block": bid})
            for m in ALIAS_REV.finditer(text):
                aliases.append({"acronym": m.group(1),
                                "expansion": trim_definition(m.group(2)),
                                "page": pno, "block": bid})
            for sent in sentences(text):
                if len(sent) < 25:
                    continue
                tags = []
                if METHOD.search(sent):
                    tags.append("uses")
                if DATASET.search(sent):
                    tags.append("evaluated_on")
                if METRIC.search(sent):
                    tags.append("reports")
                if BETTER.search(sent):
                    tags.append("better_than")
                if SUPPORT.search(sent):
                    tags.append("supports")
                if CONTRA.search(sent):
                    tags.append("contradicts")
                if LIMIT.search(sent):
                    tags.append("limitation")
                cites = CITE.findall(sent)
                if tags or cites:
                    claim_pool.append({
                        "span_id": f"sp{len(claim_pool)+1}",
                        "page": pno, "block": bid,
                        "tags": tags or ["cites"],
                        "citations": cites,
                        "text": sent[:400],
                    })

                # ---- typed entity mining, driven by sentence context ----
                # acronyms are research objects when the sentence is about
                # methods/experiments, so type them from what the sentence says
                for m in ACRONYM_TOK.finditer(sent):
                    tok = m.group(1)
                    if tok in ("ABSTRACT",) or len(tok) < 2:
                        continue
                    etype = "method"
                    if DATASET.search(sent) and not METHOD.search(sent):
                        etype = "dataset"
                    add_candidate(etype, tok, pno, bid, sent)

                # an explicit "Full Name (ABC)" expansion is the canonical
                # method name; keep the expansion as label and the acronym as alias
                for m in list(ALIAS.finditer(sent)) + list(ALIAS_REV.finditer(sent)):
                    exp = trim_definition(m.group(1) if len(m.group(1)) > len(m.group(2)) else m.group(2))
                    acr = (m.group(2) if len(m.group(1)) > len(m.group(2)) else m.group(1)).strip()
                    if exp and exp.lower() not in SENT_INITIAL_STR:
                        add_candidate("method", exp, pno, bid, sent)
                        for c in candidates:
                            if c["type"] == "method" and c["label"].lower() == exp.lower():
                                if acr not in c["aliases"]:
                                    c["aliases"].append(acr)
                                break

                # metrics named explicitly, with or without a threshold
                for m in METRIC_TOK.finditer(sent):
                    add_candidate("metric", m.group(1), pno, bid, sent)

                # a capitalised token inside a dataset sentence is the dataset
                if DATASET.search(sent):
                    for m in NAMED.finditer(sent):
                        tok = m.group(1)
                        if not tok[0].isupper() or tok.lower() in SENT_INITIAL:
                            continue
                        if ACRONYM_TOK.fullmatch(tok):
                            continue
                        add_candidate("dataset", tok, pno, bid, sent)

                # "... retrieval on WikiRet", "... evaluated on SQuAD": a named
                # object governed by an experiment preposition is a dataset even
                # when the sentence never says the word "dataset"
                if re.search(r"\b(?:retrieval|evaluat|train|test|benchmark|experiment)", sent, re.I):
                    for m in DATASET_PREP.finditer(sent):
                        tok = m.group(1)
                        if tok[0].isupper() and tok.lower() not in SENT_INITIAL:
                            add_candidate("dataset", tok, pno, bid, sent)

                for c in CITE.findall(sent):
                    add_candidate("cited_work", f"[{c}]", pno, bid, sent)
                if LIMIT.search(sent):
                    add_candidate("limitation", sent[:120].strip(), pno, bid, sent)
                if BETTER.search(sent) and METRIC.search(sent):
                    add_candidate("finding", sent[:120].strip(), pno, bid, sent)

    anchor_index = {bid: {"page": rec[0], "chars": len(normalize(rec[1].get("text") or ""))}
                    for bid, rec in blocks.items()}

    # Point each acronym at the definition it should be merged into, so alias
    # normalisation is an explicit instruction rather than a guess. Both halves
    # stay as candidates: dropping either would hide a real occurrence.
    by_label = {c["label"].lower(): c for c in candidates}
    for pair in aliases:
        acr, exp = pair["acronym"], pair["expansion"]
        if not exp:
            continue
        exp_c = by_label.get(exp.lower())
        acr_c = by_label.get(acr.lower())
        if exp_c and acr_c and acr_c is not exp_c:
            acr_c.setdefault("merge_into", exp_c["label"])
            if acr not in exp_c["aliases"]:
                exp_c["aliases"].append(acr)
        elif exp_c and acr not in exp_c["aliases"]:
            exp_c["aliases"].append(acr)

    return {
        "source": {
            "pages": len(parse.get("pages", [])),
            "backend": (parse.get("meta") or {}).get("backend"),
            "has_text_layer": (parse.get("meta") or {}).get("has_text_layer", True),
        },
        "metadata": metadata,
        "candidates": candidates,
        "aliases": aliases,
        "claim_pool": claim_pool,
        "anchor_index": anchor_index,
        "relation_vocabulary": [
            {"type": "uses_method", "arity": 2, "symmetric": False},
            {"type": "evaluated_on", "arity": 2, "symmetric": False},
            {"type": "reports_metric", "arity": 2, "symmetric": False},
            {"type": "better_than", "arity": 2, "symmetric": False},
            {"type": "supports", "arity": 2, "symmetric": False},
            {"type": "contradicts", "arity": 2, "symmetric": False},
            {"type": "cites", "arity": 2, "symmetric": False},
            {"type": "alias_of", "arity": 2, "symmetric": True},
            {"type": "part_of", "arity": 2, "symmetric": False},
        ],
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--parse", required=True)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    with open(args.parse, encoding="utf-8-sig") as f:
        parse = json.load(f)
    doc = build(parse)
    with open(args.out, "w", encoding="utf-8", newline="\n") as f:
        json.dump(doc, f, ensure_ascii=False, indent=1)
    by_type = {}
    for c in doc["candidates"]:
        by_type[c["type"]] = by_type.get(c["type"], 0) + 1
    print(f"{len(doc['candidates'])} candidates {by_type}, "
          f"{len(doc['aliases'])} alias pairs, {len(doc['claim_pool'])} evidence spans")
    print(f"-> {args.out}")


if __name__ == "__main__":
    main()
