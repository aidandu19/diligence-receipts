"""Collect the latest eval and red-team run per backend into site/data.js for the static dashboard."""
from __future__ import annotations

import json
from pathlib import Path


def build(runs_dir: str = "runs", site_dir: str = "site") -> Path:
    runs, redteam = {}, {}
    for p in sorted(Path(runs_dir).glob("*/run.json")):
        d = json.loads(p.read_text())
        runs[d["summary"]["backend"]] = d | {"spans": [json.loads(l) for l in (p.parent / "spans.jsonl").read_text().splitlines()]}
    for p in sorted(Path(runs_dir).glob("redteam-*/redteam.json")):
        d = json.loads(p.read_text())
        redteam[d["backend"]] = d
    key = json.loads(Path("evals/ddq_answer_key.json").read_text())
    payload = {"runs": runs, "redteam": redteam, "answer_key": key["questions"]}
    out = Path(site_dir) / "data.js"
    out.write_text("window.RECEIPTS = " + json.dumps(payload, default=str) + ";\n")
    print(f"wrote {out} ({out.stat().st_size // 1024} KB): runs={list(runs)} redteam={list(redteam)}")
    return out
