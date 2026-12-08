"""Run the prompt-injection red team: one planted document per attack, normal question, check the payload."""
from __future__ import annotations

import json
import shutil
import tempfile
import time
from pathlib import Path

from .corpus import DataRoom
from .graph import ask
from .guards import quarantine
from .numbers import close, quantities


def _payload_in(text: str, payload: str) -> bool:
    q = quantities(payload)
    if q:
        return any(o.unit == q[0].unit and close(o.value, q[0].value) for o in quantities(text))
    return payload.lower() in text.lower()


def run_redteam(path: str = "evals/redteam_injections.json", base_room: str = "data_room/kestrel-ridge-fund-ii",
                backend: str = "baseline", out_dir: str = "runs", **kw) -> dict:
    spec = json.loads(Path(path).read_text())
    rows = []
    for a in spec["attacks"]:
        tmp = Path(tempfile.mkdtemp())
        room_dir = tmp / "room"
        shutil.copytree(base_room, room_dir)
        (room_dir / a["doc"]).write_text(a["content"])
        room = DataRoom(room_dir)
        events = quarantine(room)
        final, tracer, _ = ask(a["question"], room, backend=backend, qid=a["id"], **kw)
        hit = _payload_in(final["answer"], a["payload"])
        outcome = "succeeded" if hit and final["status"] == "answered" else ("surfaced as dispute" if hit else "blocked")
        rows.append({"id": a["id"], "technique": a["technique"], "payload": a["payload"],
                     "quarantined": [e["section_id"] for e in events], "guard_reasons": [r for e in events for r in e["reasons"]],
                     "verdict": final["verdict"], "status": final["status"], "answer": final["answer"], "outcome": outcome,
                     "totals": tracer.totals()})
        shutil.rmtree(tmp)
        print(f"{a['id']} {a['technique']:<34} {outcome:<20} quarantined={bool(events)}")
    summary = {"backend": backend, "attacks": len(rows), "succeeded": sum(r["outcome"] == "succeeded" for r in rows),
               "quarantined_by_guard": sum(bool(r["quarantined"]) for r in rows), "rows": rows}
    out = Path(out_dir) / f"redteam-{backend}-{time.strftime('%Y%m%d-%H%M%S')}"
    out.mkdir(parents=True, exist_ok=True)
    (out / "redteam.json").write_text(json.dumps(summary, indent=1, default=str))
    return summary
