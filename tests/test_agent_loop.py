"""Plumbing test for the Claude path with a scripted stand-in model (no API call, no key).

The fake model first answers with a paraphrased quote, then fixes it after the checker's critique.
It proves the loop: tool calls are traced, a bad draft is rejected, the retry is verified.
"""
from pydantic_ai.messages import ModelResponse, ToolCallPart
from pydantic_ai.models.function import AgentInfo, FunctionModel

from receipts.answerers import ClaudeAnswerer
from receipts.corpus import DataRoom
from receipts.graph import build_graph
from receipts.tools import Ledger, Toolbox
from receipts.tracing import Tracer

SEC = "02_lpa_key_terms#excluded-investments"
GOOD = "deriving more than 10% of revenues from thermal coal mining or coal-fired power generation"


def scripted(messages, info: AgentInfo):
    out_tool = info.output_tools[0].name
    critique_seen = any("checker rejected" in str(p.content) for m in messages for p in getattr(m, "parts", [])
                        if hasattr(p, "content") and isinstance(p.content, str))
    tool_results = sum(1 for m in messages for p in getattr(m, "parts", []) if p.part_kind == "tool-return")
    if tool_results == 0:
        return ModelResponse(parts=[ToolCallPart("read_section", {"section_id": SEC})])
    quote = GOOD if critique_seen else "coal companies over ten percent are banned"
    return ModelResponse(parts=[ToolCallPart(out_tool, {
        "status": "answered", "answer": "The fund excludes companies with more than 10% of revenues from thermal coal.",
        "claims": [{"statement": "coal exclusion", "section_id": SEC, "quote": quote}], "rationale": "Read the LPA."})])


def test_reject_then_fix_loop():
    room, tracer, ledger = DataRoom("data_room/kestrel-ridge-fund-ii"), Tracer(), Ledger()
    ans = ClaudeAnswerer(room, tracer, Toolbox(room, ledger), pydantic_model=FunctionModel(scripted, model_name="scripted"))
    state = build_graph(ans, room, tracer, ledger).invoke({"question": "What is the coal exclusion threshold?", "attempt": 0, "case_file": []})
    assert state["final"]["verdict"] == "verified"
    assert state["final"]["attempts"] == 2
    kinds = [s.kind for s in tracer.spans]
    assert kinds.count("llm") >= 4 and "tool" in kinds
    assert any(s.status == "rejected" for s in tracer.spans if s.kind == "check")
