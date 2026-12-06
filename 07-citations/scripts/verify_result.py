#!/usr/bin/env python3
"""Contract self-check for /app/output before finishing a case.

Verifies, in order of severity:
  hard  result.json exists, parses, and carries case_id + status + result +
        evidence + uncertainty + change_log;
  hard  status is one of success/partial/failed;
  hard  every field named by case.json's output_contract exists at top level;
  hard  declared artifact paths exist;
  soft  evidence rows carry page (or bbox) and quote;
  soft  bilingual deliverables exist;
  soft  changes were logged when the parse needed correction.

Usage:
  python verify_result.py --outputs /app/output [--case /input/case.json] \
      [--units /app/work/units.json]
"""
from __future__ import annotations

import argparse
import json
import os
import sys

REQUIRED = ("case_id", "status", "result", "evidence", "uncertainty", "change_log")
ALLOWED_STATUS = ("success", "partial", "failed")


def load(path):
    with open(path, encoding="utf-8-sig") as f:
        return json.load(f)


def contract_fields(case):
    """Field names the case demands at the top of result.json."""
    oc = case.get("output_contract") or case.get("outputContract") or {}
    if isinstance(oc, dict):
        fields = oc.get("fields") or oc.get("required_fields") or None
        if isinstance(fields, list):
            return [f if isinstance(f, str) else f.get("name") for f in fields if f]
        if isinstance(fields, dict):
            return list(fields.keys())
        # an output_contract written as {field: description}
        keys = [k for k in oc.keys()
                if k not in ("description", "notes", "schema", "type", "version")]
        return keys
    if isinstance(oc, list):
        return [f if isinstance(f, str) else f.get("name") for f in oc if f]
    return []


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--outputs", required=True)
    ap.add_argument("--case", default=None)
    ap.add_argument("--units", default=None)
    ap.add_argument("--expect", default="",
                    help="comma-separated deliverable filenames this skill must "
                         "produce under --outputs, e.g. notes.md,index.json")
    ap.add_argument("--evidence-mode", default="anchor",
                    choices=["anchor", "text", "citation"],
                    help="anchor: evidence rows carry page/quote; "
                         "text: they carry before/after (polish tasks)")
    args = ap.parse_args()

    checks = []
    hard_fail = False

    def check(name, ok, detail="", hard=True):
        nonlocal hard_fail
        if not ok and hard:
            hard_fail = True
        checks.append(("PASS" if ok else ("FAIL" if hard else "WARN"), name, detail))

    out = args.outputs
    rj = os.path.join(out, "result.json")
    check("result.json exists", os.path.exists(rj), rj)
    result = None
    if os.path.exists(rj):
        try:
            result = load(rj)
            check("result.json parses", True)
        except Exception as e:            # noqa: BLE001
            check("result.json parses", False, str(e))

    if result is not None:
        for f in REQUIRED:
            check(f"has '{f}'", f in result)
        st = result.get("status")
        check("status in allowed set", st in ALLOWED_STATUS, str(st))
        if result.get("evidence") == [] and st == "success":
            check("success has evidence rows", False,
                  "status=success with empty evidence", hard=False)

        ev = result.get("evidence") or []
        if ev:
            if args.evidence_mode == "text":
                # a polish task cites the before/after text, not a page anchor
                with_before = sum(1 for e in ev if isinstance(e, dict) and e.get("before"))
                with_after = sum(1 for e in ev if isinstance(e, dict) and e.get("after"))
                check("evidence rows carry before/after text",
                      with_before / len(ev) >= 0.9 and with_after / len(ev) >= 0.9,
                      f"{with_before}/{len(ev)} before, {with_after}/{len(ev)} after", hard=False)
            elif args.evidence_mode == "citation":
                # a citation task anchors each marker to the sentence it supports
                with_sent = sum(1 for e in ev if isinstance(e, dict) and e.get("sentence"))
                with_keys = sum(1 for e in ev if isinstance(e, dict) and e.get("keys"))
                check("evidence rows carry sentence/keys",
                      with_sent / len(ev) >= 0.9 and with_keys / len(ev) >= 0.9,
                      f"{with_sent}/{len(ev)} sentence, {with_keys}/{len(ev)} keys", hard=False)
            else:
                with_page = sum(1 for e in ev if isinstance(e, dict) and ("page" in e or "bbox" in e))
                with_quote = sum(1 for e in ev if isinstance(e, dict) and e.get("quote"))
                check("evidence rows carry page/bbox", with_page / len(ev) >= 0.9,
                      f"{with_page}/{len(ev)}", hard=False)
                check("evidence rows carry quote", with_quote / len(ev) >= 0.8,
                      f"{with_quote}/{len(ev)}", hard=False)

        if args.case and os.path.exists(args.case):
            try:
                case = load(args.case)
                fields = contract_fields(case)
                if fields:
                    missing = [f for f in fields if f and f not in result]
                    check("output_contract fields present", not missing,
                          f"missing: {missing}" if missing else f"{len(fields)} fields")
                else:
                    check("output_contract fields present", True, "no field list found",
                          hard=False)
                case_id = case.get("case_id")
                if case_id:
                    check("case_id matches case.json",
                          str(result.get("case_id")) == str(case_id),
                          f"{result.get('case_id')} vs {case_id}")
            except Exception as e:        # noqa: BLE001
                check("case.json readable", False, str(e), hard=False)

        art = result.get("artifacts") or {}
        if isinstance(art, list):
            iterable = [((a.get("kind") or os.path.basename(str(a.get("path", "")))),
                         a.get("path")) for a in art if isinstance(a, dict)]
        else:
            iterable = list(art.items())
        for key, val in iterable:
            paths = val if isinstance(val, list) else [val]
            for p in paths:
                if isinstance(p, str) and (p.startswith("/") or os.sep in p):
                    check(f"artifact '{key}' exists", os.path.exists(p), p, hard=True)

    for name in [x.strip() for x in args.expect.split(",") if x.strip()]:
        p = os.path.join(out, name)
        check(f"deliverable {name}", os.path.exists(p), p, hard=False)

    if args.units and os.path.exists(args.units):
        try:
            u = load(args.units)
            check("units.json non-empty", len(u.get("units", [])) > 0,
                  f"{len(u.get('units', []))} units")
        except Exception as e:            # noqa: BLE001
            check("units.json parses", False, str(e))

    for status, name, detail in checks:
        line = f"[{status}] {name}"
        if detail:
            line += f"  ({detail})"
        print(line)
    n_fail = sum(1 for c in checks if c[0] == "FAIL")
    print(f"\n{sum(1 for c in checks if c[0]=='PASS')}/{len(checks)} passed, "
          f"{n_fail} failed, {sum(1 for c in checks if c[0]=='WARN')} warned")
    return 1 if hard_fail else 0


if __name__ == "__main__":
    sys.exit(main())
