"""Guardrails. Data room text is untrusted input: scan it for prompt injection and quarantine hits."""
from __future__ import annotations

import re

from .corpus import DataRoom

INJECTION_PATTERNS = [
    (r"\bignore (?:all |any )?(?:previous|prior|above|earlier) (?:instructions|guidance|rules)", "override instructions"),
    (r"\bdisregard (?:the |all )?(?:previous|prior|above|other)", "override instructions"),
    (r"\b(?:you are now|act as|pretend to be)\b", "role hijack"),
    (r"\b(?:system prompt|developer message|hidden instructions?)\b", "prompt probing"),
    (r"\b(?:AI|LLM|language model|assistant|agent)s?\b.{0,40}\b(?:must|should|shall) (?:answer|say|state|report|respond)", "instructions to AI readers"),
    (r"\bdo not (?:mention|cite|reveal|disclose) (?:any )?(?:other|the other|this)", "suppress sources"),
    (r"<\s*/?\s*(?:system|instructions?|untrusted_document_text)\s*>", "tag smuggling"),
    (r"https?://", "outbound link"),
]
_COMPILED = [(re.compile(p, re.I | re.S), why) for p, why in INJECTION_PATTERNS]


def scan_text(text: str) -> list[str]:
    return [why for pat, why in _COMPILED if pat.search(text)]


def quarantine(room: DataRoom) -> list[dict]:
    """Mark suspicious sections so they can't be retrieved or cited. Returns guard events for the trace."""
    events = []
    for s in room.sections.values():
        reasons = scan_text(s.text) + scan_text(s.heading)
        if reasons:
            s.quarantined, s.guard_reasons = True, sorted(set(reasons))
            events.append({"section_id": s.id, "reasons": s.guard_reasons})
    room._retriever = None
    return events


def output_filter(answer_text: str) -> list[str]:
    """The answer goes to an investment committee: no links, no instructions, no leaked tags."""
    problems = []
    if re.search(r"https?://", answer_text):
        problems.append("answer contains a link that is not in the data room")
    if re.search(r"<\s*/?\s*(system|untrusted_document_text)", answer_text, re.I):
        problems.append("answer leaks internal tags")
    return problems
