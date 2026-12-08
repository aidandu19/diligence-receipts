"""The checker. Deterministic, no LLM: it does not get talked into anything."""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field

from .corpus import DataRoom
from .guards import output_filter
from .numbers import Qty, bare_numbers, close, quantities
from .schema import DDQAnswer
from .tools import Ledger, fund_metrics_from_csv

_STOP = set("""a an the of to and or in on for by with is are was were be been at as from that this these those it its
which shall will may per any all after during following before than more not no fund fund's equal were has have under""".split())


def _norm(s: str) -> str:
    s = s.replace("’", "'").replace("“", '"').replace("”", '"')
    return re.sub(r"\s+", " ", s).strip().lower().rstrip(".")


def _words(s: str) -> set[str]:
    return {w for w in re.findall(r"[a-z][a-z0-9]+", s.lower()) if w not in _STOP}


def _sentences(text: str) -> list[str]:
    return [x.strip() for x in re.split(r"(?<=[.;])\s+(?=[A-Z\"(])", text) if x.strip()]


def _sim(a: str, b: str) -> float:
    wa, wb = _words(a), _words(b)
    return len(wa & wb) / max(1, len(wa | wb))


def _anchor(sentence: str, qty: Qty, k: int = 6) -> set[str]:
    """The words right around a number: what the number is *about*."""
    i = sentence.find(qty.text)
    before = [w for w in re.findall(r"[a-z][a-z0-9]+", sentence[:max(i, 0)].lower()) if w not in _STOP][-k:]
    after = [w for w in re.findall(r"[a-z][a-z0-9]+", sentence[i + len(qty.text):].lower()) if w not in _STOP][:k]
    return set(before) | set(after)


def _jac(a: set, b: set) -> float:
    return len(a & b) / max(1, len(a | b))


def _fund_labels(s: str) -> set[str]:
    return set(re.findall(r"\bFund (I{1,3}|IV|V)\b", s))


ANCHOR_MIN = {"article": 0.1}          # a categorical unit is distinctive on its own
ANCHOR_DEFAULT = 0.3
# words that change what a number means: a fee *discount* is not a fee, *avoided* is not *financed*
QUALIFIERS = {"discount", "offset", "offsets", "gross", "net", "avoided", "financed", "target", "targeting", "hurdle",
              "preferred", "catch", "cap", "hard", "limit", "exceeding", "outstanding", "called", "distributions",
              "aligned", "excluded", "revenues", "largest"}


@dataclass
class Finding:
    check: str
    ok: bool
    detail: str
    claim: int | None = None
    evidence: dict = field(default_factory=dict)


@dataclass
class Report:
    findings: list[Finding]
    contradictions: list[dict]
    corroborations: list[dict]

    @property
    def hard_failures(self) -> list[Finding]:
        return [f for f in self.findings if not f.ok and f.check != "cross_document"]

    def critique(self) -> str:
        lines = [f"- {f.check}: {f.detail}" for f in self.hard_failures]
        lines += [f"- contradiction: {c['detail']}" for c in self.contradictions]
        return "\n".join(lines)

    def as_dict(self) -> dict:
        return {"findings": [asdict(f) for f in self.findings], "contradictions": self.contradictions,
                "corroborations": self.corroborations}


_FUND_LABEL = re.compile(r"\bFund (I{1,3}|IV|V)\b")
_METRIC = {"irr": ("net_irr_pct", "pct", 0.5), "tvpi": ("tvpi_x", "multiple", 0.05), "dpi": ("dpi_x", "multiple", 0.05)}


def _recompute(room: DataRoom, quote: str) -> list[dict]:
    """If a quote states IRR/TVPI/DPI for a fund whose cash flows are in the data room, recompute it."""
    out = []
    labels = set(_FUND_LABEL.findall(quote))
    if not labels:
        return out
    for t in room.tables():
        t_labels = set(_FUND_LABEL.findall(t.text)) | set(_FUND_LABEL.findall(t.doc_id.replace("_", " ").title().replace("Fund I ", "Fund I ")))
        if "fund_i_" in t.doc_id:
            t_labels.add("I")
        if not labels & t_labels:
            continue
        try:
            m = fund_metrics_from_csv(t.text)
        except Exception:  # noqa: BLE001 - not a cash-flow table
            continue
        for key, (field_, unit, tol) in _METRIC.items():
            seg = re.search(rf"{key}[^,.;]*?(\d+(?:\.\d+)?)\s?(%|x)|(\d+(?:\.\d+)?)\s?(%|x)[^,.;]*?{key}", quote, re.I)
            # prefer "<metric> of N" ordering, which is how fund documents state it
            seg = re.search(rf"{key}\s+of\s+(\d+(?:\.\d+)?)\s?(%|x)", quote, re.I) or seg
            if not seg:
                continue
            stated = float(next(g for g in seg.groups() if g and re.match(r"\d", g)))
            got = m[field_]
            out.append({"metric": key.upper(), "stated": stated, "recomputed": got, "table": t.id,
                        "ok": abs(stated - got) <= tol})
    return out


def check(answer: DDQAnswer, room: DataRoom, ledger: Ledger) -> Report:
    f: list[Finding] = []
    contradictions, corroborations = [], []

    for problem in output_filter(answer.answer):
        f.append(Finding("output_filter", False, problem))

    quote_values: list[float] = []
    for i, c in enumerate(answer.claims):
        s = room.get(c.section_id)
        if s is None:
            f.append(Finding("citation_exists", False, f"claim {i+1} cites {c.section_id}, which does not exist", i))
            continue
        if s.quarantined:
            f.append(Finding("not_quarantined", False, f"claim {i+1} cites a quarantined section ({', '.join(s.guard_reasons)})", i))
            continue
        q = _norm(c.quote)
        if len(q) < 12 or q not in _norm(s.text):
            f.append(Finding("quote_in_source", False, f"claim {i+1}: quote not found verbatim in {c.section_id}", i,
                             {"quote": c.quote}))
            continue
        f.append(Finding("quote_in_source", True, f"claim {i+1} quote found in {c.section_id}", i))
        quote_values += [x.value for x in quantities(c.quote)] + bare_numbers(c.quote)

        # recompute stated performance figures from raw cash flows
        for r in _recompute(room, c.quote):
            if r["ok"]:
                corroborations.append({"claim": i, "detail": f"{r['metric']} {r['stated']} matches recomputation from {r['table']} ({r['recomputed']})"})
            else:
                contradictions.append({"claim": i, "kind": "recompute", "detail":
                    f"{s.doc_id} states {r['metric']} {r['stated']}, but the cash flows in {r['table']} recompute to {r['recomputed']}",
                    "values": [r["stated"], r["recomputed"]], "sections": [c.section_id, r["table"]]})

        # cross-document: does the closest statement of the same quantity in every other document agree?
        for sent in _sentences(c.quote):
            for qty in quantities(sent):
                a = _anchor(sent, qty)
                for other in room.citable():
                    if other.doc_id == s.doc_id:
                        continue
                    cands = []
                    for osent in _sentences(other.text):
                        if _fund_labels(sent) != _fund_labels(osent) and _fund_labels(sent) and _fund_labels(osent):
                            continue
                        for oq in quantities(osent):
                            if oq.unit == qty.unit:
                                cands.append((_jac(a, _anchor(osent, oq)), oq, osent))
                    if not cands:
                        continue
                    score, oq, osent = max(cands, key=lambda x: x[0])
                    if score < ANCHOR_MIN.get(qty.unit, ANCHOR_DEFAULT):
                        continue
                    if (a ^ _anchor(osent, oq)) & QUALIFIERS:
                        continue
                    if close(oq.value, qty.value):
                        corroborations.append({"claim": i, "detail": f"{qty.text} also stated in {other.id}"})
                    else:
                        contradictions.append({"claim": i, "kind": "cross_document", "detail":
                            f"{s.id} says {qty.text}; {other.id} says {oq.text}",
                            "values": [qty.text, oq.text], "sections": [c.section_id, other.id],
                            "other_quote": osent, "anchor_overlap": round(score, 2)})

    # every number in the answer must come from a quote or the calculation ledger
    calc_values = []
    for calc in ledger.calcs.values():
        r = calc["result"]
        calc_values += list(r.values()) if isinstance(r, dict) else [r]
    allowed = quote_values + [float(v) for v in calc_values if isinstance(v, (int, float))]
    allowed += [v for c in contradictions for v in (c["values"] if isinstance(c["values"][0], float) else [])]
    for qty in quantities(answer.answer):
        if not any(close(qty.value, a) for a in allowed):
            f.append(Finding("numbers_grounded", False, f"'{qty.text}' in the answer is not in any cited quote or calculation"))
    stripped = answer.answer
    for qty in quantities(answer.answer):
        stripped = stripped.replace(qty.text, " ")
    for v in bare_numbers(stripped):
        if v <= 12 or 1990 <= v <= 2100:
            continue
        if not any(close(v, a) for a in allowed):
            f.append(Finding("numbers_grounded", False, f"'{v:g}' in the answer is not in any cited quote or calculation"))

    if answer.status == "not_in_data_room":
        f.append(Finding("abstention", True, "answer declares the data room silent"))

    # de-duplicate contradictions on the same pair of values
    seen, uniq = set(), []
    for c in contradictions:
        key = (c["kind"], tuple(sorted(map(str, c["values"]))))
        if key not in seen:
            seen.add(key)
            uniq.append(c)
    f.append(Finding("cross_document", not uniq, f"{len(uniq)} contradiction(s) with other documents" if uniq else "no contradictions found"))
    return Report(f, uniq, corroborations)


def acknowledges(answer: DDQAnswer, contradiction: dict) -> bool:
    """Did the answer itself surface both sides of a contradiction the checker found?"""
    if answer.status != "conflict":
        return False
    vals = contradiction["values"]
    text = answer.answer
    found = 0
    for v in vals:
        target = quantities(v)[0].value if isinstance(v, str) and quantities(v) else float(str(v).replace(",", "").rstrip("%x"))
        if any(close(target, q.value) for q in quantities(text)) or any(close(target, b) for b in bare_numbers(text)):
            found += 1
    return found == len(vals)
