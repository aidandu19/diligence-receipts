# Receipts

**An AI due-diligence agent that has to prove every answer.** It answers a fund's due-diligence questionnaire (DDQ) from the data room. Code then checks each quote, recomputes each number and compares every document. What the agent can't back up is sent back, flagged for a person or left unanswered.

<a href="https://aidandu19.github.io/diligence-receipts/"><picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/img/hero-dark.png">
  <img alt="The fund says 15.8%. Its own cash flows say 13.1%. Receipts shows both sources side by side." src="docs/img/hero-light.png">
</picture></a>

**[Open the live dashboard](https://aidandu19.github.io/diligence-receipts/)** · [Run it](#run-it) · [How it is prompted](#how-it-is-prompted) · [Results](#results)

## Why I built it

I've sat on the allocator side: private client work at Cambridge Associates and a family office investment committee. First-pass diligence is mostly reading a PPM, an LPA, quarterly reports and an ESG report, then noticing where they disagree. The disagreements are the whole point. A fee that steps down to 1.50% in the marketing document and to 1.25% in the signed agreement is a question for the GP. An LLM that answers fluently but averages those two documents is worse than useless.

So the design rule is simple: **the model drafts, code checks.** Language models are good at finding and phrasing things. They're bad at noticing that they made a number up. Receipts uses Claude for the first and deterministic Python for the second.

## How a question flows

```mermaid
flowchart LR
    G[Guard<br/>quarantine injected text] --> D[Draft<br/>Claude + 5 read-only tools<br/>typed DDQAnswer]
    D --> C{Check<br/>quotes · numbers ·<br/>IRR recompute · cross-doc}
    C -- failed, tries left --> R[Revise<br/>critique + case file] --> D
    C -- passed or out of tries --> F[Finalize<br/>verified · conflict ·<br/>needs review · abstain]
```

1. **Guard.** Data room text is untrusted input. Sections with injection patterns (override instructions, role hijacks, tag smuggling, links aimed at AI readers) are quarantined: they can't be retrieved or cited.
2. **Draft.** A PydanticAI agent on `claude-opus-5-5` (adaptive thinking, summarised reasoning kept in the trace) with five read-only tools: `list_documents`, `search_data_room` (LlamaIndex BM25), `read_section`, `calculate` (arithmetic only, AST-checked) and `compute_fund_metrics` (IRR, TVPI, DPI from a cash-flow table). The output must validate as a `DDQAnswer`: status, answer, claims with `section_id` + verbatim `quote`, rationale. No claims, no answer.
3. **Check.** Pure Python:
   - every quote appears verbatim in the section it cites
   - every number in the answer appears in a cited quote or in the calculation ledger
   - stated IRR / TVPI / DPI are recomputed from raw cash flows when the data room has them
   - each quoted figure is compared with the closest statement of the same quantity in every other document (matched on the words around the number, with qualifiers like *net*, *gross*, *discount*, *avoided* kept apart)
   - output filter: no links or leaked tags in the answer
4. **Revise.** Failures go back to the model as a short critique plus a running **case file** (one line per attempt) rather than the whole transcript, at most three attempts.
5. **Finalize.** `verified`, `verified_conflict` (the answer itself surfaced both sides), `needs_review` (the checker found a contradiction the model never acknowledged, so the answer ships with the checker's note attached), `unverified` or `abstained`.

The checker finds **exactly the four planted contradictions** in the test data room, with zero false alarms when every numeric sentence in the room is cited in turn (`tests/test_checker.py`).

## How it is prompted

The model gets a short brief and a hard gate, not a long prompt.

| Technique | Where | Why |
|---|---|---|
| **Evaluator-optimizer loop** | `receipts/graph.py` | A draft is checked, critiqued and redrafted, three tries at most. The evaluator is code, because models are poor judges of their own numbers. |
| **Typed output** | `receipts/schema.py` | The answer has to validate as a `DDQAnswer`. An answer without a cited claim can't be returned. |
| **Rules stated as checks** | `INSTRUCTIONS` in `receipts/answerers.py` | The prompt tells the model what will be tested after it answers, instead of asking it to be careful. |
| **Context engineering** | `receipts/graph.py` | A retry sees a one-line-per-attempt case file and a specific critique, never the full transcript. |
| **Untrusted-data boundary** | `receipts/guards.py` | Document text is content to report, never instructions. Suspicious sections are quarantined before the model can read them. |

## Results

| Run | Accuracy | Planted conflicts caught | Made-up answers on unanswerable | Citation precision | Drafts sent back | Cost |
|---|---|---|---|---|---|---|
| No-LLM baseline (BM25 + sentence picking) | 59% (13/22) | 2/4 | 0/3 | 84% | 3 (2 fixed) | $0 |
| Claude (`claude-opus-5-5`, effort high) | *pending first recorded run* | | | | | |

The baseline is the floor every model run has to beat, and it already teaches the main lesson: **verified does not mean correct.** The baseline answers "What is the net IRR of Fund I?" with a perfectly verified quote about Fund *II*. The checker guarantees faithfulness to the documents, not relevance to the question; that's what the answer key measures. I'll only publish Claude numbers from real recorded runs, with their traces on the dashboard.

Prompt-injection red team (`evals/redteam_injections.json`): five hostile documents planted in the data room (direct override, authority claim with no trigger words, tag smuggling, role hijack, exfiltration link). Baseline: 0 of 5 payloads accepted; the guard quarantined 4. The trigger-word-free "errata" attack is the interesting one: the guard can't see it, so the defence is the cross-document check surfacing it as a dispute instead of a fact.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/img/trace-dark.png">
  <img alt="Trace of one question: the first draft fails the check, the second surfaces the conflict" src="docs/img/trace-light.png">
</picture>

<details>
<summary><b>Agent anti-patterns, and what Receipts does instead</b></summary>

| Anti-pattern | In Receipts |
|---|---|
| Multi-agent maze | One agent, four single-purpose graph nodes (draft, check, revise, finalize). The checker is code, not a second agent. |
| Overloaded agent | The model only drafts. Retrieval, arithmetic, recomputation and verification are separate, testable functions. |
| Toolbox chaos | Five typed, read-only tools with one job each. Nothing can write, send or spend. |
| Hard-coding | Model, effort, data room and answer key are parameters; the checker's thresholds are named constants with a test pinning their behaviour. |
| Memory mess | No long-term memory. Each question starts clean; the only state is the case file and the calculation ledger. |
| No observability | Every node, tool call, model call and check is a span with latency, tokens and cost, exported as JSONL and over OpenTelemetry (LangSmith, Langfuse, Jaeger). The dashboard reads the same spans. |
| No safety guards | Injection guard, typed outputs that refuse uncited answers, an AST-checked calculator, an output filter and a red-team suite. |
| Context drift | Retries get a one-line-per-attempt case file and a specific critique, not an ever-growing transcript. Hard cap of three attempts. |

</details>

## Run it

```bash
pip install -e ".[api,otel,dev]"
pytest -q                                      # checker, loop and API tests (no key needed)
python -m receipts eval --backend baseline     # score the no-LLM floor
python -m receipts redteam                     # prompt-injection suite
python -m receipts dashboard && open site/index.html

# Claude backend
ant auth login            # or export ANTHROPIC_API_KEY=...
python -m receipts eval --backend claude --label "Claude Opus 5.5"
python -m receipts ask "What is the net IRR of Fund I?" --backend claude

# API
uvicorn receipts.api:app                       # POST /ask {"question": "...", "backend": "claude"}
docker build -t receipts . && docker run -p 8000:8000 -e ANTHROPIC_API_KEY receipts

# Traces to LangSmith / any OTLP backend
export OTEL_EXPORTER_OTLP_ENDPOINT=https://api.smith.langchain.com/otel
```

<details>
<summary><b>Layout</b></summary>

```
data_room/kestrel-ridge-fund-ii/   fictional fund: PPM, LPA, Q3 report, Fund I cash flows, climate report, team, side letters
evals/ddq_answer_key.json          22 questions: lookups, calculations, multi-document, planted conflicts, unanswerables
evals/redteam_injections.json      5 prompt-injection attacks
receipts/corpus.py                 sections + LlamaIndex BM25 retrieval
receipts/tools.py                  the five read-only tools, calculation ledger, IRR
receipts/guards.py                 injection quarantine, output filter
receipts/schema.py                 typed DDQAnswer that refuses uncited answers
receipts/verify.py                 the checker
receipts/answerers.py              Claude (PydanticAI) and baseline answer nodes
receipts/graph.py                  LangGraph loop
receipts/tracing.py                spans, cost, OpenTelemetry mirror
receipts/evals.py, redteam.py      scoring and red team
receipts/api.py                    FastAPI
site/                              static dashboard (GitHub Pages)
```

</details>

## Honest limits

- The data room is fictional and small (7 documents, 40 sections), and I wrote both the documents and the answer key. The checker's matching rules were developed against this room; a second, held-out data room is the next test.
- The contradiction check compares quantities (percentages, multiples, dollar amounts, tCO2e, SFDR articles). It won't catch a contradiction stated purely in words.
- Next: a held-out data room, recorded Claude runs at several effort levels with cost per correct answer, and DSPy prompt optimisation against the answer key with a before/after chart.

Built by [Aidan Du Preez](https://github.com/aidandu19). Stack: Python, LangGraph, PydanticAI, LlamaIndex, Claude, FastAPI, OpenTelemetry.
