"""Pull typed quantities out of text so they can be compared, not just string-matched."""
from __future__ import annotations

import re
from dataclasses import dataclass

_NUM = r"\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?"
_PATTERNS = [
    ("article", re.compile(r"\bArticle\s+(\d+)\b", re.I)),
    ("pct", re.compile(rf"({_NUM})\s?%")),
    ("multiple", re.compile(rf"({_NUM})\s?x\b")),
    ("tco2e", re.compile(rf"({_NUM})\s?tCO2e", re.I)),
    ("usd_bn", re.compile(rf"\$\s?({_NUM})\s?(?:bn|billion)\b", re.I)),
    ("usd_m", re.compile(rf"\$\s?({_NUM})\s?(?:m|mn|million)\b", re.I)),
]
_BARE = re.compile(rf"(?<![\w.])({_NUM})(?![\w.])")


@dataclass(frozen=True)
class Qty:
    unit: str
    value: float
    text: str


def _f(s: str) -> float:
    return float(s.replace(",", ""))


def quantities(text: str) -> list[Qty]:
    out, taken = [], []
    for unit, pat in _PATTERNS:
        for m in pat.finditer(text):
            if any(a <= m.start() < b for a, b in taken):
                continue
            taken.append(m.span())
            v = _f(m.group(1))
            if unit == "usd_bn":
                unit_, v = "usd_m", v * 1000
            else:
                unit_ = unit
            out.append(Qty(unit_, v, m.group(0)))
    return out


def bare_numbers(text: str) -> list[float]:
    vals = []
    for m in _BARE.finditer(text):
        try:
            vals.append(_f(m.group(1)))
        except ValueError:
            pass
    return vals


def close(a: float, b: float, tol: float = 0.051) -> bool:
    return abs(a - b) <= max(tol, 0.005 * max(abs(a), abs(b)))
