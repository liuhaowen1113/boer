#!/usr/bin/env python3
"""Self-check for the final deliverable under /app/output.

Checks result.json validity and required fields, deck.pptx presence,
rendered previews, and basic evidence completeness. Exits non-zero if any
hard requirement fails; prints a PASS/FAIL/WARN checklist.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--outputs", required=True)
    ap.add_argument("--parse", default=None)
    args = ap.parse_args()

    out = Path(args.outputs)
    checks = []
    hard_fail = False

    def check(name, ok, detail="", hard=True):
        nonlocal hard_fail
        status = "PASS" if ok else ("FAIL" if hard else "WARN")
        if not ok and hard:
            hard_fail = True
        checks.append((status, name, detail))

    # result.json
    rj = out / "result.json"
    check("result.json exists", rj.exists(), str(rj))
    result = None
    if rj.exists():
        try:
            result = json.loads(rj.read_text(encoding="utf-8-sig"))
            check("result.json valid JSON", True)
        except Exception as e:
            check("result.json valid JSON", False, str(e))
    if result is not None:
        for field in ("case_id", "status", "result", "evidence",
                      "uncertainty", "change_log"):
            check(f"result.json has '{field}'", field in result)
        if "status" in result:
            check("status in allowed set",
                  result["status"] in ("success", "partial", "failed"),
                  str(result["status"]))
        # evidence completeness: result entries should carry page refs
        res = result.get("result", {})
        pages_refs = 0
        total = 0
        for key in ("sections", "tables", "figures", "formulas", "answers"):
            for item in res.get(key, []) if isinstance(res.get(key), list) else []:
                if isinstance(item, dict):
                    total += 1
                    if "page" in item or "evidence" in item:
                        pages_refs += 1
        if total:
            check("result items carry page/evidence refs",
                  pages_refs / total >= 0.8,
                  f"{pages_refs}/{total} have refs", hard=False)
        else:
            check("result items carry page/evidence refs", True, "no items")

    # deck + previews
    pptx = out / "deck.pptx"
    check("deck.pptx exists", pptx.exists(), str(pptx))
    pdf = out / "deck.pdf"
    check("deck.pdf rendered", pdf.exists(), str(pdf), hard=False)
    pngs = sorted((out / "preview").glob("*.png")) if (out / "preview").exists() else []
    check("deck preview PNG(s)", len(pngs) > 0,
          f"{len(pngs)} png under preview/", hard=False)

    # parse file if given
    if args.parse:
        pp = Path(args.parse)
        check("parse.json exists", pp.exists(), str(pp))
        if pp.exists():
            try:
                pj = json.loads(pp.read_text(encoding="utf-8-sig"))
                check("parse.json has pages", len(pj.get("pages", [])) > 0)
                check("parse.json status ok/partial",
                      pj.get("status") in ("ok", "partial"), pj.get("status"))
            except Exception as e:
                check("parse.json valid JSON", False, str(e))

    for status, name, detail in checks:
        line = f"[{status}] {name}"
        if detail:
            line += f"  ({detail})"
        print(line)
    print(f"\n{sum(1 for c in checks if c[0]=='PASS')}/{len(checks)} passed, "
          f"{sum(1 for c in checks if c[0]=='FAIL')} failed, "
          f"{sum(1 for c in checks if c[0]=='WARN')} warned")
    return 1 if hard_fail else 0


if __name__ == "__main__":
    sys.exit(main())
