"""Load a data room into citable sections and retrieve over them with BM25 (LlamaIndex)."""
from __future__ import annotations

import csv
import io
import re
from dataclasses import dataclass, field
from pathlib import Path

from llama_index.core.schema import TextNode
from llama_index.retrievers.bm25 import BM25Retriever


@dataclass
class Section:
    id: str          # "<doc_id>#<slug>", the unit every claim must cite
    doc_id: str
    doc_title: str
    heading: str
    text: str
    quarantined: bool = False          # set by the injection guard
    guard_reasons: list[str] = field(default_factory=list)


def _slug(s: str) -> str:
    s = re.sub(r"\(.*?\)", "", s).lower()
    return re.sub(r"[^a-z0-9]+", "-", s).strip("-")


def _split_markdown(doc_id: str, raw: str) -> list[Section]:
    title, preamble, out = doc_id, [], []
    heading, buf = None, []

    def flush():
        if heading and "".join(buf).strip():
            out.append(Section(f"{doc_id}#{_slug(heading)}", doc_id, title, heading, " ".join(l.strip() for l in buf if l.strip())))

    for line in raw.splitlines():
        if line.startswith("# "):
            title = line[2:].strip()
        elif line.startswith("## "):
            flush()
            heading, buf = line[3:].strip(), []
        elif heading is None:
            preamble.append(line)
        else:
            buf.append(line)
    flush()
    if "".join(preamble).strip():
        out.insert(0, Section(f"{doc_id}#about", doc_id, title, "About", " ".join(l.strip() for l in preamble if l.strip())))
    return out


def _csv_section(doc_id: str, raw: str) -> list[Section]:
    rows = list(csv.DictReader(io.StringIO(raw)))
    notes = " ".join(r.get("note", "") for r in rows if r.get("note"))
    return [Section(f"{doc_id}#table", doc_id, doc_id.replace("_", " "), "Table", raw.strip() + ("\n" + notes if notes else ""))]


class DataRoom:
    def __init__(self, root: str | Path):
        self.root = Path(root)
        self.sections: dict[str, Section] = {}
        for p in sorted(self.root.iterdir()):
            if p.name.lower() == "readme.md" or p.suffix not in {".md", ".csv"}:
                continue
            raw = p.read_text()
            secs = _split_markdown(p.stem, raw) if p.suffix == ".md" else _csv_section(p.stem, raw)
            for s in secs:
                self.sections[s.id] = s
        self._retriever = None

    # retrieval -----------------------------------------------------------------
    def _build(self):
        nodes = [TextNode(id_=s.id, text=f"{s.doc_title}. {s.heading}. {s.text}") for s in self.citable()]
        self._retriever = BM25Retriever.from_defaults(nodes=nodes, similarity_top_k=min(6, len(nodes)))

    def citable(self) -> list[Section]:
        return [s for s in self.sections.values() if not s.quarantined]

    def search(self, query: str, k: int = 5) -> list[tuple[Section, float]]:
        if self._retriever is None:
            self._build()
        hits = self._retriever.retrieve(query)
        return [(self.sections[h.node.node_id], float(h.score or 0)) for h in hits[:k]]

    def get(self, section_id: str) -> Section | None:
        return self.sections.get(section_id)

    def documents(self) -> dict[str, str]:
        return {s.doc_id: s.doc_title for s in self.sections.values()}

    def tables(self) -> list[Section]:
        return [s for s in self.citable() if s.id.endswith("#table")]
