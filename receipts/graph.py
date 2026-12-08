"""The agent as a small LangGraph: draft -> check -> (revise | finalize).

Four single-purpose nodes, one bounded loop. The model drafts; deterministic code checks.
A running case file (not the whole transcript) carries what happened into each retry.
"""
from __future__ import annotations

from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph
from pydantic import ValidationError

from .corpus import DataRoom
from .schema import DDQAnswer
from .tools import Ledger
from .tracing import Tracer
from .verify import acknowledges, check

MAX_ATTEMPTS = 3


class CaseState(TypedDict, total=False):
    qid: str
    question: str
    attempt: int
    draft: dict | None
    report: dict
    critique: str
    case_file: list[str]
    contradictions: list[dict]
    final: dict


def build_graph(answerer, room: DataRoom, tracer: Tracer, ledger: Ledger):
    def draft(state: CaseState) -> dict[str, Any]:
        attempt = state.get("attempt", 0) + 1
        with tracer.span(f"draft#{attempt}", "node", attempt=attempt) as s:
            try:
                ans = answerer.answer(state["question"], critique=state.get("critique", ""),
                                      case_summary="\n".join(state.get("case_file", [])),
                                      contradictions=state.get("contradictions") or None)
                s.attrs.update(status=ans.status, claims=len(ans.claims))
                return {"attempt": attempt, "draft": ans.model_dump()}
            except ValidationError as e:  # typed output refused: no receipts, no answer
                s.status, s.attrs["error"] = "error", str(e)[:300]
                return {"attempt": attempt, "draft": None, "critique": f"- schema: {e.errors()[0]['msg']}"}

    def check_node(state: CaseState) -> dict[str, Any]:
        with tracer.span(f"check#{state['attempt']}", "check") as s:
            if state.get("draft") is None:
                s.status = "error"
                return {"report": {"findings": [], "contradictions": []},
                        "case_file": state.get("case_file", []) + [f"Attempt {state['attempt']}: output failed schema validation."]}
            ans = DDQAnswer(**state["draft"])
            rep = check(ans, room, ledger)
            unacked = [c for c in rep.contradictions if not acknowledges(ans, c)]
            hard = rep.hard_failures
            s.attrs.update(hard_failures=len(hard), contradictions=len(rep.contradictions), unacknowledged=len(unacked),
                           checks=", ".join(sorted({f.check for f in rep.findings})))
            if hard or unacked:
                s.status = "rejected"
            note = (f"Attempt {state['attempt']}: status={ans.status}, cited "
                    f"{', '.join(c.section_id for c in ans.claims) or 'nothing'}; "
                    + ("checker passed." if not (hard or unacked) else f"checker raised {len(hard)} failure(s), {len(unacked)} unacknowledged contradiction(s)."))
            critique = "\n".join([f"- {f.check}: {f.detail}" for f in hard] + [f"- contradiction: {c['detail']}" for c in unacked])
            return {"report": rep.as_dict() | {"unacknowledged": unacked, "hard": [f.detail for f in hard]},
                    "critique": critique, "contradictions": unacked,
                    "case_file": state.get("case_file", []) + [note]}

    def route(state: CaseState) -> str:
        rep = state["report"]
        failed = state.get("draft") is None or rep.get("hard") or rep.get("unacknowledged")
        return "draft" if failed and state["attempt"] < MAX_ATTEMPTS else "finalize"

    def finalize(state: CaseState) -> dict[str, Any]:
        with tracer.span("finalize", "node") as s:
            rep, d = state["report"], state.get("draft")
            if d is None or rep.get("hard"):
                verdict = "unverified"
                final = {"status": "not_in_data_room", "answer": "No verified answer: the agent could not back its draft with receipts. Sent for human review.",
                         "claims": [], "rationale": "; ".join(rep.get("hard", []))[:500]}
            elif rep.get("unacknowledged"):
                verdict = "needs_review"
                notes = " ".join(f"Checker: {c['detail']}." for c in rep["unacknowledged"])
                final = d | {"status": "conflict", "answer": f"{d['answer']} {notes}"}
            elif d["status"] == "conflict":
                verdict = "verified_conflict"
                final = d
            elif d["status"] == "not_in_data_room":
                verdict = "abstained"
                final = d
            else:
                verdict = "verified"
                final = d
            s.attrs.update(verdict=verdict, attempts=state["attempt"])
            return {"final": final | {"verdict": verdict, "attempts": state["attempt"],
                                      "corroborations": rep.get("corroborations", []),
                                      "contradictions": rep.get("contradictions", [])}}

    g = StateGraph(CaseState)
    g.add_node("draft", draft)
    g.add_node("check", check_node)
    g.add_node("finalize", finalize)
    g.add_edge(START, "draft")
    g.add_edge("draft", "check")
    g.add_conditional_edges("check", route, {"draft": "draft", "finalize": "finalize"})
    g.add_edge("finalize", END)
    return g.compile()


def ask(question: str, room: DataRoom, backend: str = "baseline", qid: str = "adhoc", **kw) -> tuple[dict, Tracer, Ledger]:
    from .answerers import make_answerer
    from .tools import Toolbox

    tracer, ledger = Tracer(), Ledger()
    answerer = make_answerer(backend, room, tracer, Toolbox(room, ledger), **kw)
    graph = build_graph(answerer, room, tracer, ledger)
    with tracer.span("ddq_question", "node", qid=qid, question=question, backend=backend):
        state = graph.invoke({"qid": qid, "question": question, "attempt": 0, "case_file": []},
                             {"recursion_limit": 4 * MAX_ATTEMPTS + 4})
    final = state["final"] | {"calcs": ledger.calcs, "case_file": state.get("case_file", [])}
    return final, tracer, ledger
