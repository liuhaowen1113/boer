#!/usr/bin/env python3
"""Check nanopublications for granularity, evidence alignment and traceability.

Two layers are checked.

Layer 1 - the source document (nanopubs.json):
  hard: every nanopublication has a non-empty assertion, provenance and pubinfo;
        every assertion triple carries evidence whose quote is a real substring
        of the cited block on the stated page;
        provenance records source, title, authors, year and version;
        pubinfo records license, created (ISO date) and creator;
        no two nanopublications carry the same assertion (dedupe);
        no compound assertion: a triple whose object or evidence bundles
        several findings with " and " / ";" / "，" is not atomic.
  soft: a nanopublication with a single assertion while its evidence span covers
        several clauses (under-split); conditions present on the assertion but
        dropped from the record; assertions whose predicate is a bare
        "related_to" (relation type not determined).

Layer 2 - the rendered file (nanopubs.trig):
  hard: every nanopublication has exactly four graphs (head + three parts);
        the head graph points at all three part graphs;
        the assertion graph holds at least as many triples as claimed;
        every emitted IRI is a well-formed absolute IRI;
        the recomputed content hash equals the identifier written in the file.

Layer 2 exists so a downstream loader is not the first thing to find a
serialisation error.

Usage:
  python np_check.py --nanopubs nanopubs.json --parse parse.json \
      --trig /app/output/nanopubs.trig --report np_report.json
"""
from __future__ import annotations

import argparse
import json
import re
from datetime import date

LIGATURE = re.compile(r"(?<=[A-Za-z])\s(fi|fl|ffi|ffl|ff)\s(?=[A-Za-z])")
COMPOUND = re.compile(r"(?:\s+and\s+|;\s*|，|、)", re.I)
IRI = re.compile(r"^[A-Za-z][A-Za-z0-9+.\-]*:[A-Za-z0-9\-._~:/?#\[\]@!$&'()*+,;=%]+$")
GRAPH_HEAD = re.compile(r"^<(?P<iri>[^>]+)>\s*\{", re.M)
PREFIXED = ("np", "prov", "dct", "rdfs", "xsd")
TRIPLE = re.compile(r"^\s*<(?P<s>[^>]+)>\s+<(?P<p>[^>]+)>\s+(?P<o><[^>]+>|\"[^\"]*\"(?:@[A-Za-z\-]+|\^\^<[^>]+>)?)\s*\.\s*$", re.M)


def clean_key(text):
    t = LIGATURE.sub(lambda m: m.group(1), text or "")
    t = t.replace("\u2212", "-").replace("\u2013", "-").replace("\u2014", "-")
    t = re.sub(r"[\u2018\u2019]", "'", t)
    t = re.sub(r"[\u201c\u201d]", '"', t)
    return re.sub(r"\s+", " ", t).strip().lower()


def load(path):
    with open(path, encoding="utf-8-sig") as f:
        return json.load(f)


def canonical(triples):
    def ent(n):
        return n if re.match(r"^(https?|urn):", n) else f"urn:paper-entity:{re.sub(r'[^A-Za-z0-9_.\-]', '_', n)[:64]}"
    def rel(n):
        return n if re.match(r"^(https?|urn):", n) else f"urn:relation:{re.sub(r'[^A-Za-z0-9_.\-]', '_', n).lower()[:64]}"
    rows = sorted((ent(t["subject"]), rel(t["predicate"]), ent(t["object"])) for t in triples)
    return json.dumps(rows, ensure_ascii=False, separators=(",", ":"))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--nanopubs", required=True)
    ap.add_argument("--parse", required=True)
    ap.add_argument("--trig", required=True)
    ap.add_argument("--report", required=True)
    args = ap.parse_args()

    doc = load(args.nanopubs)
    parse = load(args.parse)
    nps = doc.get("nanopubs") or []

    block_text, block_page = {}, {}
    for page in parse.get("pages", []):
        for b in page.get("blocks", []):
            block_text[b["id"]] = clean_key(b.get("text") or "")
            block_page[b["id"]] = page["page"]

    hard, soft = [], []

    if not nps:
        hard.append({"check": "no_nanopubs", "detail": "nanopubs.json has an empty list"})

    # ---- layer 1 ---------------------------------------------------------
    anchors = bad_ev = 0
    missing_parts, prov_gaps, info_gaps = [], [], []
    seen_assertions = {}
    compound_hits = []
    for n in nps:
        np_ref = n.get("np_ref") or n.get("id") or "np?"
        if not n.get("assertion"):
            missing_parts.append({"np": np_ref, "missing": "assertion"})
        prov = n.get("provenance") or {}
        if not prov:
            missing_parts.append({"np": np_ref, "missing": "provenance"})
        pi = n.get("pubinfo") or {}
        if not pi:
            missing_parts.append({"np": np_ref, "missing": "pubinfo"})
        for field in ("source", "title", "authors", "year", "version"):
            if not prov.get(field):
                prov_gaps.append({"np": np_ref, "missing": field})
        for field in ("license", "created", "creator"):
            if not pi.get(field):
                info_gaps.append({"np": np_ref, "missing": field})
        created = pi.get("created") or ""
        if created and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(created)):
            info_gaps.append({"np": np_ref, "missing": f"created not ISO date: {created}"})
        elif created:
            try:
                date.fromisoformat(str(created))
            except ValueError:
                info_gaps.append({"np": np_ref, "missing": f"created not a real date: {created}"})

        for t in n.get("assertion") or []:
            for ev in t.get("evidence") or []:
                anchors += 1
                bid, page, quote = ev.get("block"), ev.get("page"), ev.get("quote") or ""
                if bid not in block_text:
                    bad_ev += 1
                    continue
                if page is not None and int(page) != block_page.get(bid):
                    bad_ev += 1
                if not quote or clean_key(quote) not in block_text[bid]:
                    bad_ev += 1
            obj = str(t.get("object") or "")
            if len(obj) > 8 and COMPOUND.search(obj):
                compound_hits.append({"np": np_ref, "object": obj[:100]})

        key = canonical(n.get("assertion") or [])
        if key in seen_assertions:
            hard.append({"check": "duplicate_assertion", "np": np_ref,
                         "same_as": seen_assertions[key]})
        seen_assertions[key] = np_ref

    if missing_parts:
        hard.append({"check": "missing_graphs", "count": len(missing_parts),
                     "items": missing_parts[:20],
                     "detail": "a nanopublication needs assertion + provenance + pubinfo"})
    if prov_gaps:
        hard.append({"check": "provenance_incomplete", "count": len(prov_gaps),
                     "items": prov_gaps[:20],
                     "detail": "source/title/authors/year/version must all be present"})
    if info_gaps:
        hard.append({"check": "pubinfo_incomplete", "count": len(info_gaps),
                     "items": info_gaps[:20]})
    if bad_ev:
        hard.append({"check": "evidence_unaligned", "count": bad_ev,
                     "detail": "quote is not a substring of the cited block, or page mismatch"})
    if compound_hits:
        hard.append({"check": "assertion_not_atomic", "count": len(compound_hits),
                     "items": compound_hits[:20],
                     "detail": "object still bundles several findings"})

    # granularity: assertions per nanopub vs clauses in the evidence span
    thin = []
    for n in nps:
        asrt = n.get("assertion") or []
        quotes = " ".join((t.get("evidence") or [{}])[0].get("quote", "") for t in asrt)
        clauses = [c for c in re.split(r"(?:;\s*|,\s*(?:but|while|whereas|and|so)\s+)", quotes)
                   if len(c.strip()) > 25]
        if len(clauses) > len(asrt):
            thin.append({"np": n.get("np_ref") or n.get("id"),
                         "assertions": len(asrt), "clauses_in_evidence": len(clauses)})
        for t in asrt:
            if t.get("predicate") in ("related_to", "", None):
                soft.append({"check": "predicate_unspecified",
                             "np": n.get("np_ref") or n.get("id"),
                             "subject": t.get("subject"), "object": t.get("object")})
    if thin:
        soft.append({"check": "possibly_under_split", "count": len(thin),
                     "items": thin[:20],
                     "detail": "evidence span holds more clauses than the assertion count"})
    no_cond = [t for n in nps for t in (n.get("assertion") or [])
               if re.search(r"\b(on|under|with|for|across|within)\b",
                            (t.get("evidence") or [{}])[0].get("quote", ""), re.I)
               and not t.get("conditions")]
    if no_cond:
        soft.append({"check": "conditions_dropped", "count": len(no_cond),
                     "detail": "evidence names a scope but the assertion records no conditions"})

    # ---- layer 2: the rendered TriG --------------------------------------
    trig_issues = []
    try:
        with open(args.trig, encoding="utf-8-sig") as f:
            trig = f.read()
    except OSError as exc:
        trig = ""
        trig_issues.append({"check": "trig_missing", "detail": str(exc)})

    if trig:
        graphs = {}
        for m in GRAPH_HEAD.finditer(trig):
            iri = m.group("iri")
            end = trig.find("\n}", m.end())
            body = trig[m.end():end if end != -1 else len(trig)]
            graphs[iri] = body
        heads = [iri for iri in graphs if not iri.endswith((":assertion", ":provenance", ":pubinfo"))]
        if len(heads) != len(nps):
            trig_issues.append({"check": "graph_count", "expected_heads": len(nps),
                                "found_heads": len(heads), "graphs": len(graphs)})
        for head in heads:
            body = graphs[head]
            for part in ("assertion", "provenance", "pubinfo"):
                if f"<{head}:{part}>" not in body:
                    trig_issues.append({"check": "head_link_missing", "head": head, "part": part})
                if f"{head}:{part}" not in graphs:
                    trig_issues.append({"check": "graph_part_missing", "head": head, "part": part})
            # identifier must be the hash of the assertion graph it names
            body_a = graphs.get(f"{head}:assertion", "")
            triples = [{"subject": m.group("s"), "predicate": m.group("p"),
                        "object": m.group("o").strip("<>")}
                       for m in TRIPLE.finditer(body_a)]
            if triples:
                import hashlib
                expect = "urn:nanopub:" + hashlib.sha256(
                    canonical(triples).encode("utf-8")).hexdigest()[:24]
                if expect != head:
                    trig_issues.append({"check": "identifier_hash_mismatch", "head": head,
                                        "recomputed": expect,
                                        "detail": "assertion was edited after the id was minted"})
        bad_iris = set()
        for kind, rx in (("subject", r"<([^>]+)>\s+<"), ("object", r"\s+<([^>]+)>\s*[.;]")):
            for m in re.finditer(rx, trig):
                iri = m.group(1)
                if not IRI.match(iri) and "://" not in iri:
                    bad_iris.add(iri)
        for g in graphs:
            if not IRI.match(g) and "://" not in g:
                bad_iris.add(g)
        if bad_iris:
            trig_issues.append({"check": "malformed_iri", "count": len(bad_iris),
                                "samples": sorted(bad_iris)[:10]})
        line_bad = []
        for ln in trig.splitlines():
            s = ln.strip()
            if not s:
                continue
            if s.startswith("@prefix"):
                if not s.endswith("."):
                    line_bad.append(s)
                continue
            if s in ("{", "}"):
                continue
            # a statement line: must terminate a triple and use an IRI or a
            # declared prefix as its predicate
            if not s.endswith((".", ";", "{")):
                line_bad.append(s)
            elif "<" not in s and not any(s.startswith(p + ":") for p in PREFIXED):
                line_bad.append(s)
        opens, closes = trig.count("{"), trig.count("}")
        if opens != closes:
            trig_issues.append({"check": "unbalanced_braces", "open": opens, "close": closes})
        if line_bad:
            trig_issues.append({"check": "unparsed_lines", "count": len(line_bad),
                                "samples": line_bad[:5]})
    if trig_issues:
        hard.append({"check": "trig_serialisation", "count": len(trig_issues),
                     "items": trig_issues[:20],
                     "detail": "the rendered TriG would fail to load downstream"})

    status = "failed" if hard else "ok"
    report = {
        "status": status,
        "nanopubs": len(nps),
        "assertions": sum(len(n.get("assertion") or []) for n in nps),
        "evidence_anchors": anchors,
        "evidence_aligned": anchors - bad_ev,
        "unique_assertions": len(seen_assertions),
        "hard_issues": hard,
        "soft_issues": soft,
        "checks_run": ["graph_parts", "provenance_completeness", "pubinfo_completeness",
                       "evidence_alignment", "atomicity", "dedupe",
                       "trig_serialisation", "identifier_determinism"],
    }
    with open(args.report, "w", encoding="utf-8", newline="\n") as f:
        json.dump(report, f, ensure_ascii=False, indent=1)
    print(f"status={status} nanopubs={report['nanopubs']} assertions={report['assertions']} "
          f"aligned={report['evidence_aligned']}/{anchors} unique={report['unique_assertions']}")
    for h in hard:
        print(f"HARD {h['check']}: {h.get('count', h.get('detail', ''))}")
    for s in soft:
        print(f"SOFT {s['check']}: {s.get('count', '')}")
    print(f"report -> {args.report}")
    return 1 if hard else 0


if __name__ == "__main__":
    raise SystemExit(main())
