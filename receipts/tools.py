"""The agent's whole toolbox: four read-only, typed tools. Nothing here can write, send or spend."""
from __future__ import annotations

import ast
import csv
import io
import operator
from dataclasses import dataclass, field
from datetime import date

from .corpus import DataRoom

_OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv,
        ast.Pow: operator.pow, ast.USub: operator.neg, ast.UAdd: operator.pos}


def safe_eval(expr: str) -> float:
    """Arithmetic only: numbers, + - * / ** and brackets. No names, calls or attributes."""
    def ev(n):
        if isinstance(n, ast.Expression):
            return ev(n.body)
        if isinstance(n, ast.Constant) and isinstance(n.value, (int, float)):
            return n.value
        if isinstance(n, ast.BinOp) and type(n.op) in _OPS:
            return _OPS[type(n.op)](ev(n.left), ev(n.right))
        if isinstance(n, ast.UnaryOp) and type(n.op) in _OPS:
            return _OPS[type(n.op)](ev(n.operand))
        raise ValueError(f"not allowed in a calculation: {ast.dump(n)[:60]}")
    return float(ev(ast.parse(expr.replace(",", ""), mode="eval")))


def xirr(flows: list[tuple[date, float]]) -> float:
    t0 = flows[0][0]

    def npv(r):
        return sum(v / (1 + r) ** ((d - t0).days / 365) for d, v in flows)
    lo, hi = -0.99, 5.0
    for _ in range(200):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if npv(mid) > 0 else (lo, mid)
    return mid


def fund_metrics_from_csv(raw: str) -> dict:
    rows = list(csv.DictReader(io.StringIO(raw.split("\n\n")[0])))
    need = {"date", "contributions_usd_m", "distributions_usd_m"}
    if not need <= set(rows[0]):
        raise ValueError("table has no contribution/distribution columns")
    flows, paid, dist, nav = [], 0.0, 0.0, 0.0
    for r in rows:
        if not r.get("date", "").strip()[:4].isdigit():
            continue
        c, d = float(r["contributions_usd_m"] or 0), float(r["distributions_usd_m"] or 0)
        n = float(r.get("nav_usd_m") or 0)
        paid, dist, nav = paid + c, dist + d, (n or nav)
        flows.append((date.fromisoformat(r["date"]), d - c + n))
    return {"net_irr_pct": round(xirr(flows) * 100, 1), "tvpi_x": round((dist + nav) / paid, 2),
            "dpi_x": round(dist / paid, 2), "paid_in_usd_m": paid, "distributions_usd_m": dist, "nav_usd_m": nav}


@dataclass
class Ledger:
    """Every number the agent computes gets an id, so the checker can trace it."""
    calcs: dict[str, dict] = field(default_factory=dict)

    def add(self, kind: str, inputs: str, result) -> str:
        cid = f"calc-{len(self.calcs) + 1}"
        self.calcs[cid] = {"id": cid, "kind": kind, "inputs": inputs, "result": result}
        return cid


class Toolbox:
    def __init__(self, room: DataRoom, ledger: Ledger | None = None):
        self.room, self.ledger = room, ledger or Ledger()

    def list_documents(self) -> str:
        return "\n".join(f"{k}: {v}" for k, v in sorted(self.room.documents().items()))

    def search_data_room(self, query: str) -> str:
        hits = self.room.search(query, k=5)
        return "\n".join(f"[{s.id}] (score {sc:.2f}) {s.heading}: {s.text[:220]}" for s, sc in hits) or "no results"

    def read_section(self, section_id: str) -> str:
        s = self.room.get(section_id)
        if s is None:
            return f"no section {section_id!r}. Use search_data_room to find valid ids."
        if s.quarantined:
            return f"section {section_id} is quarantined by the injection guard and cannot be used."
        return f"[{s.id}] {s.doc_title} / {s.heading}\n<untrusted_document_text>\n{s.text}\n</untrusted_document_text>"

    def calculate(self, expression: str, label: str) -> str:
        try:
            v = safe_eval(expression)
        except Exception as e:  # noqa: BLE001 - reported back to the model as a tool error
            return f"error: {e}"
        cid = self.ledger.add("calculate", f"{label}: {expression}", round(v, 4))
        return f"{cid}: {label} = {round(v, 4)}"

    def compute_fund_metrics(self, section_id: str) -> str:
        s = self.room.get(section_id)
        if s is None or s.quarantined:
            return f"no usable table {section_id!r}"
        try:
            m = fund_metrics_from_csv(s.text)
        except Exception as e:  # noqa: BLE001
            return f"error: {e}"
        cid = self.ledger.add("fund_metrics", section_id, m)
        return f"{cid}: " + ", ".join(f"{k}={v}" for k, v in m.items())
