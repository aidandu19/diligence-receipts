"""Score the whole pipeline against the hand-written answer key and save a run for the dashboard."""
from __future__ import annotations

import json
import statistics
import time
from pathlib import Path

from .corpus import DataRoom
from .graph import ask
from .guards import quarantine
from .numbers import bare_numbers, close, quantities


def _has_value(text: str, want: str) -> bool:
    q = quantities(want)
    if q:
        return any(o.unit == q[0].unit and close(o.value, q[0].value) for o in quantities(text))
    if any(ch.isdigit() for ch in want):
        target = bare_numbers(want)[0]
        return any(close(target, v) for v in bare_numbers(text)) or any(close(target, o.value) for o in quantities(text))
    return want.lower() in text.lower()


def score(item: dict, final: dict) -> dict:
    status_ok = final["status"] == item["status"]
    missing = [v for v in item["must_include"] if not _has_value(final["answer"], v)]
    cited = sorted({c["section_id"].split("#")[0] for c in final.get("claims", [])})
    gold = set(item["gold_docs"])
    prec = (sum(d in gold for d in cited) / len(cited)) if cited and gold else (1.0 if not cited and not gold else 0.0)
    rec = (len(gold & set(cited)) / len(gold)) if gold else 1.0
    return {"correct": status_ok and not missing, "status_ok": status_ok, "missing": missing,
            "cited_docs": cited, "citation_precision": round(prec, 2), "citation_recall": round(rec, 2)}


def _pct(xs, p):
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(round(p * (len(xs) - 1))))] if xs else 0


def run_eval(key_path: str = "evals/ddq_answer_key.json", backend: str = "baseline", out_dir: str = "runs",
             only: list[str] | None = None, label: str | None = None, room_override: str | None = None, **kw) -> dict:
    key = json.loads(Path(key_path).read_text())
    room = DataRoom(room_override or key["data_room"])
    guard_events = quarantine(room)
    run_id = f"{backend}-{time.strftime('%Y%m%d-%H%M%S')}"
    results, spans = [], []
    for item in key["questions"]:
        if only and item["id"] not in only:
            continue
        final, tracer, _ = ask(item["question"], room, backend=backend, qid=item["id"], **kw)
        sc = score(item, final)
        tot = tracer.totals()
        results.append({"id": item["id"], "category": item["category"], "question": item["question"],
                        "expected_status": item["status"], "must_include": item["must_include"], "final": final,
                        "score": sc, "totals": tot, "trace_id": tracer.trace_id})
        spans += [r | {"qid": item["id"]} for r in tracer.rows()]
        print(f"{item['id']} {'PASS' if sc['correct'] else 'FAIL'} {final['verdict']:<17} {tot['ms']:>8.0f}ms ${tot['cost_usd']:.4f}")

    n = len(results)
    by = lambda cat: [r for r in results if r["category"] == cat]  # noqa: E731
    lat = [r["totals"]["ms"] for r in results]
    answerable = [r for r in results if r["expected_status"] != "not_in_data_room"]
    summary = {
        "run_id": run_id, "backend": backend, "label": label or backend, "model": kw.get("model"),
        "questions": n,
        "accuracy": round(sum(r["score"]["correct"] for r in results) / n, 3),
        "status_accuracy": round(sum(r["score"]["status_ok"] for r in results) / n, 3),
        "planted_conflicts_caught": f"{sum(r['final']['status'] == 'conflict' for r in by('planted_conflict'))}/{len(by('planted_conflict'))}",
        "false_answers_on_unanswerable": f"{sum(r['final']['status'] != 'not_in_data_room' for r in by('unanswerable'))}/{len(by('unanswerable'))}",
        "citation_precision": round(statistics.mean(r["score"]["citation_precision"] for r in answerable), 3),
        "citation_recall": round(statistics.mean(r["score"]["citation_recall"] for r in answerable), 3),
        "first_draft_rejected": sum(r["final"]["attempts"] > 1 for r in results),
        "fixed_after_retry": sum(r["final"]["attempts"] > 1 and r["score"]["correct"] for r in results),
        "verdicts": {v: sum(r["final"]["verdict"] == v for r in results) for v in sorted({r["final"]["verdict"] for r in results})},
        "latency_ms_p50": _pct(lat, 0.5), "latency_ms_p95": _pct(lat, 0.95),
        "cost_usd_total": round(sum(r["totals"]["cost_usd"] for r in results), 4),
        "tokens_in": sum(r["totals"]["tokens_in"] for r in results),
        "tokens_out": sum(r["totals"]["tokens_out"] for r in results),
        "llm_calls": sum(r["totals"]["llm_calls"] for r in results),
        "tool_calls": sum(r["totals"]["tool_calls"] for r in results),
        "guard_events": guard_events,
        "by_category": {c: f"{sum(r['score']['correct'] for r in by(c))}/{len(by(c))}" for c in sorted({r['category'] for r in results})},
    }
    out = Path(out_dir) / run_id
    out.mkdir(parents=True, exist_ok=True)
    (out / "run.json").write_text(json.dumps({"summary": summary, "results": results}, indent=1, default=str))
    with open(out / "spans.jsonl", "w") as f:
        for s in spans:
            f.write(json.dumps(s, default=str) + "\n")
    print(json.dumps({k: v for k, v in summary.items() if k != "guard_events"}, indent=1))
    return summary
