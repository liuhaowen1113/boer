#!/usr/bin/env python3
"""Render nanopublications to machine-readable serialisations.

A nanopublication is three named graphs: the assertion, its provenance, and the
publication info. This script turns nanopubs.json into:

  nanopubs.trig      TriG, one named graph per part, prefixed and parseable
  nanopubs.jsonld    the same content as JSON-LD
  nanopubs.nt        flattened N-Triples lines, one triple per line, for loaders
  manifest.json      counts, the identifier scheme, and a content hash per nanopub

Identifier scheme (deliberately not pretending to be a registered nanopub):
  urn:nanopub:<sha256-24>   the nanopub, derived from its assertion content
  urn:nanopub:<hash>:assertion | :provenance | :pubinfo
  urn:paper-entity:<slug>   local vocabulary for paper objects
  urn:relation:<name>       local vocabulary for relation types

Because the nanopub id is a hash of the assertion, anyone can recompute it and
notice if the assertion was edited after the id was minted.

Usage:
  python np_render.py --nanopubs nanopubs.json --parse parse.json \
      --outdir /app/output
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re

PREFIXES = {
    "np": "http://www.nanopub.org/nschema#",
    "prov": "http://www.w3.org/ns/prov#",
    "dct": "http://purl.org/dc/terms/",
    "rdfs": "http://www.w3.org/2000/01/rdf-schema#",
    "xsd": "http://www.w3.org/2001/XMLSchema#",
}
SLUG = re.compile(r"[^A-Za-z0-9_.\-]")


def slug(text):
    s = SLUG.sub("_", (text or "").strip())
    s = s.strip("._")
    return (s or "x")[:64]


def entity_iri(name):
    if re.match(r"^(https?|urn):", name or ""):
        return name
    return f"urn:paper-entity:{slug(name)}"


def relation_iri(name):
    if re.match(r"^(https?|urn):", name or ""):
        return name
    return f"urn:relation:{slug(name).lower()}"


def literal(text, lang=None, datatype=None):
    esc = (text or "").replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ")
    if datatype:
        return f'"{esc}"^^<{datatype}>'
    if lang:
        return f'"{esc}"@{lang}'
    return f'"{esc}"'


def canonical_assertion(triples):
    rows = sorted((entity_iri(t["subject"]), relation_iri(t["predicate"]),
                   entity_iri(t["object"])) for t in triples)
    return json.dumps(rows, ensure_ascii=False, separators=(",", ":"))


def nanopub_id(triples):
    return "urn:nanopub:" + hashlib.sha256(
        canonical_assertion(triples).encode("utf-8")).hexdigest()[:24]


def render_trig(nps):
    L = [f"@prefix {p}: <{iri}> ." for p, iri in PREFIXES.items()]
    L.append("")
    for n in nps:
        np_id = nanopub_id(n["assertion"])
        prov_iri = n["provenance"].get("source") or ""
        # head graph
        L.append(f"<{np_id}> {{")
        L.append(f"  <{np_id}> np:hasAssertion <{np_id}:assertion> ;")
        L.append(f"           np:hasProvenance <{np_id}:provenance> ;")
        L.append(f"           np:hasPublicationInfo <{np_id}:pubinfo> .")
        L.append("}")
        L.append("")
        # assertion graph
        L.append(f"<{np_id}:assertion> {{")
        for t in n["assertion"]:
            L.append(f"  <{entity_iri(t['subject'])}> <{relation_iri(t['predicate'])}> "
                     f"<{entity_iri(t['object'])}> .")
        L.append("}")
        L.append("")
        # provenance graph
        L.append(f"<{np_id}:provenance> {{")
        for t in n["assertion"]:
            a = f"<{entity_iri(t['subject'])}> <{relation_iri(t['predicate'])}> " \
                f"<{entity_iri(t['object'])}>"
            ev = (t.get("evidence") or [{}])[0]
            loc = "page {}, {}".format(ev.get("page"), ev.get("block"))
            L.append(f"  {a} prov:wasQuotedFrom {literal(ev.get('quote', ''), lang='en')} ;")
            L.append(f"      prov:atLocation {literal(loc)} ;")
            L.append(f"      <urn:relation:evidence-strength> "
                     f"<urn:paper-entity:{slug(t.get('strength', 'direct'))}> .")
        L.append(f"  <{np_id}:assertion> prov:wasDerivedFrom <{prov_iri}> .")
        pr = n["provenance"]
        if pr.get("title"):
            L.append(f"  <{np_id}:assertion> dct:title {literal(pr['title'])} .")
        L.append("}")
        L.append("")
        # pubinfo graph
        pi = n["pubinfo"]
        L.append(f"<{np_id}:pubinfo> {{")
        L.append(f"  <{np_id}> prov:wasGeneratedBy {literal(pi.get('created', ''), datatype='xsd:date')} .")
        L.append(f"  <{np_id}> dct:created {literal(pi.get('created', ''), datatype='xsd:date')} .")
        L.append(f"  <{np_id}> dct:license <{pi.get('license', 'urn:license:unknown')}> .")
        if pi.get("creator"):
            L.append(f"  <{np_id}> prov:wasAttributedTo <urn:paper-entity:{slug(pi['creator'])}> .")
        L.append(f"  <{np_id}> dct:hasVersion {literal(pi.get('version', 'v1'))} .")
        L.append("}")
        L.append("")
    return "\n".join(L)


def render_jsonld(nps):
    graphs = []
    for n in nps:
        np_id = nanopub_id(n["assertion"])
        graphs.append({"@id": np_id + ":assertion", "@type": "np:Assertion", "@graph": [
            {"@id": entity_iri(t["subject"]),
             relation_iri(t["predicate"]): {"@id": entity_iri(t["object"])}}
            for t in n["assertion"]]})
        graphs.append({"@id": np_id + ":provenance", "@type": "np:Provenance", "@graph": [{
            "@id": np_id + ":assertion",
            "prov:wasDerivedFrom": {"@id": n["provenance"].get("source", "")},
            "dct:title": n["provenance"].get("title", ""),
            "prov:wasQuotedFrom": [{"@value": (t.get("evidence") or [{}])[0].get("quote", ""),
                                    "@language": "en"} for t in n["assertion"]],
            "prov:atLocation": [{"@value": f"page {(t.get('evidence') or [{}])[0].get('page')}, "
                                           f"{(t.get('evidence') or [{}])[0].get('block')}"}
                                for t in n["assertion"]],
        }]})
        graphs.append({"@id": np_id + ":pubinfo", "@type": "np:PubInfo", "@graph": [{
            "@id": np_id,
            "dct:created": {"@value": n["pubinfo"].get("created", ""), "@type": "xsd:date"},
            "dct:license": {"@id": n["pubinfo"].get("license", "urn:license:unknown")},
            "dct:hasVersion": n["pubinfo"].get("version", "v1"),
            "prov:wasAttributedTo": {"@id": entity_iri(n["pubinfo"].get("creator", "unknown"))},
        }]})
    return json.dumps({"@context": {**PREFIXES, "@vocab": "urn:local:"},
                       "@graph": graphs}, ensure_ascii=False, indent=1)


def render_nt(nps):
    L = []
    for n in nps:
        np_id = nanopub_id(n["assertion"])
        L.append(f"<{np_id}> <{PREFIXES['np']}hasAssertion> <{np_id}:assertion> .")
        L.append(f"<{np_id}> <{PREFIXES['np']}hasProvenance> <{np_id}:provenance> .")
        L.append(f"<{np_id}> <{PREFIXES['np']}hasPublicationInfo> <{np_id}:pubinfo> .")
        for t in n["assertion"]:
            L.append(f"<{entity_iri(t['subject'])}> <{relation_iri(t['predicate'])}> "
                     f"<{entity_iri(t['object'])}> .")
        L.append(f"<{np_id}:assertion> <{PREFIXES['prov']}wasDerivedFrom> "
                 f"<{n['provenance'].get('source', '')}> .")
        L.append(f"<{np_id}> <{PREFIXES['dct']}license> "
                 f"<{n['pubinfo'].get('license', 'urn:license:unknown')}> .")
    return "\n".join(L) + "\n"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--nanopubs", required=True)
    ap.add_argument("--parse", required=True)
    ap.add_argument("--outdir", required=True)
    args = ap.parse_args()

    with open(args.nanopubs, encoding="utf-8-sig") as f:
        doc = json.load(f)
    with open(args.parse, encoding="utf-8-sig") as f:
        parse = json.load(f)
    nps = doc.get("nanopubs") or []
    os.makedirs(args.outdir, exist_ok=True)

    with open(os.path.join(args.outdir, "nanopubs.trig"), "w",
              encoding="utf-8", newline="\n") as f:
        f.write(render_trig(nps))
    with open(os.path.join(args.outdir, "nanopubs.jsonld"), "w",
              encoding="utf-8", newline="\n") as f:
        f.write(render_jsonld(nps))
    with open(os.path.join(args.outdir, "nanopubs.nt"), "w",
              encoding="utf-8", newline="\n") as f:
        f.write(render_nt(nps))

    manifest = {
        "identifier_scheme": {
            "nanopub": "urn:nanopub:<sha256-24 of canonical assertion>",
            "parts": "urn:nanopub:<hash>:assertion | :provenance | :pubinfo",
            "entities": "urn:paper-entity:<slug>",
            "relations": "urn:relation:<name>",
        },
        "counts": {"nanopubs": len(nps),
                   "assertions": sum(len(n["assertion"]) for n in nps),
                   "with_conditions": sum(1 for n in nps
                                          if any(t.get("conditions") for t in n["assertion"]))},
        "nanopubs": [{"nanopub_id": nanopub_id(n["assertion"]),
                      "assertions": len(n["assertion"]),
                      "source": n["provenance"].get("source", ""),
                      "created": n["pubinfo"].get("created", ""),
                      "license": n["pubinfo"].get("license", "")} for n in nps],
        "files": {"trig": os.path.join(args.outdir, "nanopubs.trig"),
                  "jsonld": os.path.join(args.outdir, "nanopubs.jsonld"),
                  "nt": os.path.join(args.outdir, "nanopubs.nt")},
        "parse": {"pages": len(parse.get("pages", [])),
                  "backend": (parse.get("meta") or {}).get("backend")},
    }
    with open(os.path.join(args.outdir, "manifest.json"), "w",
              encoding="utf-8", newline="\n") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=1)

    print(f"rendered {len(nps)} nanopubs, "
          f"{manifest['counts']['assertions']} assertion triples -> {args.outdir}")


if __name__ == "__main__":
    main()
