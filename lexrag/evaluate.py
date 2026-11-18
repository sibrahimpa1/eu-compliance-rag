"""Retrieval accuracy on 20 questions with expected articles, plus out-of-scope questions.

  python -m lexrag.evaluate                 hybrid (BM25 + dense) on the in-memory index
  python -m lexrag.evaluate --mode bm25     lexical only, no model download
  python -m lexrag.evaluate --compare       all three modes side by side

Metrics are at article level: a hit is the expected article (any paragraph of it) among the
top k distinct articles retrieved. Cross-regulation questions also report whether both
regulations made it into the top k.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .answer import NOT_COVERED_THRESHOLD
from .retrieval import Retriever

ROOT = Path(__file__).resolve().parent.parent
QUESTIONS = ROOT / "evals" / "questions.json"


def ranked_articles(result) -> list:
    out = []
    for h in result["hits"]:
        key = h.chunk.article_key
        if key not in out:
            out.append(key)
    return out


def evaluate(retriever: Retriever, k_values=(1, 3, 5), split: str = "questions") -> dict:
    data = json.loads(QUESTIONS.read_text())
    rows = []
    for q in data[split]:
        res = retriever.search(q["question"], k=6)
        arts = ranked_articles(res)
        ok = set(q["expected"]) | set(q.get("also_ok", []))
        first = next((i + 1 for i, a in enumerate(arts) if a in ok), None)
        row = {"id": q["id"], "question": q["question"], "expected": q["expected"], "also_ok": q.get("also_ok", []), "retrieved": arts[:5],
               "rank": first, "regulations": res["regulations"]}
        for k in k_values:
            row[f"hit@{k}"] = first is not None and first <= k
        if q.get("both"):
            regs = {e.split(":")[0] for e in q["expected"]}
            row["both@5"] = regs <= {a.split(":")[0] for a in arts[:5]}
        rows.append(row)
    n = len(rows)
    summary = {f"hit@{k}": round(sum(r[f"hit@{k}"] for r in rows) / n, 3) for k in k_values}
    summary["mrr"] = round(sum(1 / r["rank"] for r in rows if r["rank"]) / n, 3)
    both = [r for r in rows if "both@5" in r]
    if both:
        summary["cross_both@5"] = round(sum(r["both@5"] for r in both) / len(both), 3)
    oos = []
    if retriever.mode != "bm25" and split == "questions":
        for q in data["out_of_scope"]:
            res = retriever.search(q["question"], k=6)
            oos.append({"id": q["id"], "question": q["question"], "best_dense": round(res["best_dense"], 3),
                        "refused": res["best_dense"] < NOT_COVERED_THRESHOLD})
        in_scope_best = [retriever.search(q["question"], k=6)["best_dense"] for q in data["questions"]]
        summary["out_of_scope_refused"] = f"{sum(o['refused'] for o in oos)}/{len(oos)}"
        summary["in_scope_wrongly_refused"] = f"{sum(b < NOT_COVERED_THRESHOLD for b in in_scope_best)}/{n}"
    return {"mode": retriever.mode, "split": split, "questions": n, "summary": summary, "rows": rows, "out_of_scope": oos}


def print_report(rep: dict) -> None:
    s = rep["summary"]
    print(f"\n[{rep['split']}] mode={rep['mode']}  questions={rep['questions']}  " + "  ".join(f"{k}={v}" for k, v in s.items()))
    for r in rep["rows"]:
        mark = "ok " if r["hit@3"] else ("~  " if r["hit@5"] else "MISS")
        print(f"  {mark} {r['id']} rank={r['rank']}  expected={','.join(r['expected'])}  got={','.join(r['retrieved'][:3])}")
    for o in rep["out_of_scope"]:
        print(f"  {'refused' if o['refused'] else 'ANSWERED'} {o['id']} best_dense={o['best_dense']}  {o['question'][:60]}")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="lexrag.evaluate")
    ap.add_argument("--mode", default="hybrid", choices=["bm25", "dense", "hybrid"])
    ap.add_argument("--compare", action="store_true")
    ap.add_argument("--json", help="write the report(s) to this file")
    ap.add_argument("--min-hit5", type=float, default=0.0, help="exit 1 when hybrid hit@5 is below this")
    args = ap.parse_args(argv)
    modes = ["bm25", "dense", "hybrid"] if args.compare else [args.mode]
    reports = []
    for m in modes:
        r = Retriever(mode=m)
        reports += [evaluate(r, split="questions"), evaluate(r, split="held_out")]
    for rep in reports:
        print_report(rep)
    if args.json:
        Path(args.json).parent.mkdir(parents=True, exist_ok=True)
        Path(args.json).write_text(json.dumps(reports, indent=1))
    hybrid = [r["summary"]["hit@5"] for r in reports if r["mode"] == "hybrid" and r["split"] == "questions"]
    worst = min(hybrid) if hybrid else 1
    return 1 if worst < args.min_hit5 else 0


if __name__ == "__main__":
    sys.exit(main())
