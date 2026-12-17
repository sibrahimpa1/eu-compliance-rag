"""Workspace eval: retrieval of the client's own clauses per team, access leaks, and the obligation map.

  python -m lexrag.evaluate_workspace            prints the report; exits 1 on any leak, a missed
                                                 obligation status, or clause hit@3 below 0.85

A leak is a clause from a collection the team may not read appearing anywhere in what retrieval
returns. The gate is zero: one leak fails CI. Runs on keyword retrieval, so it needs no model.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .obligations import evaluate as obligations
from .retrieval import Retriever
from .workspace import ScopedRetriever, Workspace

ROOT = Path(__file__).resolve().parent.parent
CASES = ROOT / "evals" / "workspace.json"


def run(law=None, ws=None) -> dict:
    data = json.loads(CASES.read_text())
    law = law or Retriever(mode="bm25")
    ws = ws or Workspace()
    rows = []
    for case in data["retrieval"]:
        cols = Workspace.readable(case["team"])
        got = [h.chunk.id for h in ScopedRetriever(law, ws, cols).search(case["question"])["hits"]]
        leaked = [g for g in got if g in ws.by_id and ws.doc_of[g].collection not in cols]
        row = {**case, "got": got[:5], "leaked": leaked}
        if "expect" in case:
            row["rank"] = got.index(case["expect"]) + 1 if case["expect"] in got else None
            row["ok"] = row["rank"] is not None and row["rank"] <= 3 and not leaked
        else:
            row["ok"] = not [g for g in got if g.startswith(case["forbid"])] and not leaked
        rows.append(row)
    expect = [r for r in rows if "expect" in r]
    ob = {r["id"]: r["status"] for r in obligations(ws)}
    ob_rows = [{"id": k, "expected": v, "got": ob.get(k), "ok": ob.get(k) == v} for k, v in data["obligations"].items()]
    summary = {"clause_hit@3": round(sum(r["ok"] for r in expect) / len(expect), 3),
               "access_cases_held": f"{sum(r['ok'] for r in rows if 'forbid' in r)}/{sum(1 for r in rows if 'forbid' in r)}",
               "leaks": sum(len(r["leaked"]) for r in rows) + sum(1 for r in rows if "forbid" in r and not r["ok"]),
               "obligations_matched": f"{sum(r['ok'] for r in ob_rows)}/{len(ob_rows)}"}
    return {"summary": summary, "rows": rows, "obligations": ob_rows}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="lexrag.evaluate_workspace")
    ap.add_argument("--json")
    args = ap.parse_args(argv)
    rep = run()
    for r in rep["rows"]:
        print(f"  {'ok  ' if r['ok'] else 'FAIL'} {r['id']} [{r['team']}] {r['question'][:60]}  got={','.join(r['got'][:3])}")
    for r in rep["obligations"]:
        print(f"  {'ok  ' if r['ok'] else 'FAIL'} obligation {r['id']}: {r['got']} (expected {r['expected']})")
    print(json.dumps(rep["summary"]))
    if args.json:
        Path(args.json).parent.mkdir(parents=True, exist_ok=True)
        Path(args.json).write_text(json.dumps(rep, indent=1))
    s = rep["summary"]
    bad = s["leaks"] or s["clause_hit@3"] < 0.85 or not all(r["ok"] for r in rep["obligations"])
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
