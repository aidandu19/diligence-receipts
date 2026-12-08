"""Spans for every step: what ran, how long, how many tokens, what it cost, what it decided.

Writes plain JSONL (feeds the dashboard). If OTEL_EXPORTER_OTLP_ENDPOINT is set it also mirrors
spans over OpenTelemetry with GenAI semantic-convention attributes, so LangSmith, Langfuse,
Honeycomb or Jaeger can ingest the same traces.
"""
from __future__ import annotations

import json
import os
import time
import uuid
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field

# $ per million tokens (input, output). Source: Anthropic pricing, cached Nov 2026.
PRICES = {"claude-opus-5-5": (4.0, 20.0), "claude-sonnet-5-5": (2.0, 10.0), "claude-haiku-5-5": (0.10, 0.50)}


def cost_usd(model: str, tokens_in: int, tokens_out: int) -> float:
    pin, pout = PRICES.get(model, (0.0, 0.0))
    return round(tokens_in / 1e6 * pin + tokens_out / 1e6 * pout, 6)


@dataclass
class Span:
    trace_id: str
    span_id: str
    parent_id: str | None
    name: str
    kind: str                     # node | tool | llm | check | guard
    start: float
    end: float = 0.0
    status: str = "ok"
    attrs: dict = field(default_factory=dict)
    tokens_in: int = 0
    tokens_out: int = 0
    cost_usd: float = 0.0

    @property
    def ms(self) -> float:
        return round((self.end - self.start) * 1000, 1)


class Tracer:
    def __init__(self, trace_id: str | None = None):
        self.trace_id = trace_id or uuid.uuid4().hex[:16]
        self.spans: list[Span] = []
        self._stack: list[str] = []
        self._otel = _otel_tracer()

    @contextmanager
    def span(self, name: str, kind: str, **attrs):
        s = Span(self.trace_id, uuid.uuid4().hex[:12], self._stack[-1] if self._stack else None, name, kind,
                 time.time(), attrs=dict(attrs))
        self.spans.append(s)
        self._stack.append(s.span_id)
        otel_cm = self._otel.start_as_current_span(name) if self._otel else None
        otel_span = otel_cm.__enter__() if otel_cm else None
        try:
            yield s
        except Exception as e:
            s.status, s.attrs["error"] = "error", f"{type(e).__name__}: {e}"
            raise
        finally:
            s.end = time.time()
            self._stack.pop()
            if otel_span is not None:
                _mirror(otel_span, s)
                otel_cm.__exit__(None, None, None)

    def record_llm(self, s: Span, model: str, tokens_in: int, tokens_out: int):
        s.tokens_in += tokens_in
        s.tokens_out += tokens_out
        s.cost_usd = round(s.cost_usd + cost_usd(model, tokens_in, tokens_out), 6)
        s.attrs["model"] = model

    def rows(self) -> list[dict]:
        return [{**asdict(s), "ms": s.ms} for s in self.spans]

    def totals(self) -> dict:
        llm = [s for s in self.spans if s.kind == "llm"]
        root = [s for s in self.spans if s.parent_id is None]
        return {"tokens_in": sum(s.tokens_in for s in llm), "tokens_out": sum(s.tokens_out for s in llm),
                "cost_usd": round(sum(s.cost_usd for s in llm), 6), "llm_calls": len(llm),
                "tool_calls": sum(1 for s in self.spans if s.kind == "tool"),
                "ms": round(sum(s.ms for s in root), 1)}


def write_jsonl(path: str, rows: list[dict]):
    with open(path, "a") as f:
        for r in rows:
            f.write(json.dumps(r, default=str) + "\n")


# OpenTelemetry mirror ------------------------------------------------------------
_OTEL = None


def _otel_tracer():
    global _OTEL
    if _OTEL is not None or not os.environ.get("OTEL_EXPORTER_OTLP_ENDPOINT"):
        return _OTEL
    try:
        from opentelemetry import trace
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
        from opentelemetry.sdk.resources import Resource
        from opentelemetry.sdk.trace import TracerProvider
        from opentelemetry.sdk.trace.export import BatchSpanProcessor
    except ImportError:
        return None
    provider = TracerProvider(resource=Resource.create({"service.name": "diligence-receipts"}))
    provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter()))
    trace.set_tracer_provider(provider)
    _OTEL = trace.get_tracer("receipts")
    return _OTEL


def _mirror(otel_span, s: Span):
    otel_span.set_attribute("receipts.kind", s.kind)
    if s.kind == "llm":
        otel_span.set_attribute("gen_ai.system", "anthropic")
        otel_span.set_attribute("gen_ai.request.model", s.attrs.get("model", ""))
        otel_span.set_attribute("gen_ai.usage.input_tokens", s.tokens_in)
        otel_span.set_attribute("gen_ai.usage.output_tokens", s.tokens_out)
    for k, v in s.attrs.items():
        if isinstance(v, (str, int, float, bool)):
            otel_span.set_attribute(f"receipts.{k}", v)
