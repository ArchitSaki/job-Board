# Agents

Two LangGraph graphs. Both end at a human checkpoint, and both work with no LLM configured.

> **Principle:** LLMs are used only where reasoning adds value. Normalisation, deduplication,
> ranking, scoring arithmetic and the provenance guard contain **no model calls** — they are
> deterministic code, so they are testable, free and identical on every run.

---

## Discovery graph

`app/agents/discovery_graph.py`

```
START → discover → deduplicate → analyze_jd → match_candidate → rank → END
                                                                        ↑
                                                          human review
```

| Node | LLM? | Does |
|---|---|---|
| `discover` | no | Fetch and persist from every enabled connector |
| `deduplicate` | no | Link cross-source duplicates; demote non-canonical rows |
| `analyze_jd` | optional | Embed + extract structured requirements (cached) |
| `match_candidate` | optional | Score each job for the candidate |
| `rank` | no | Recompute ranking with freshness and source-quality boosts |

The graph **ends** at ranking. Choosing what to pursue is the human's job; nothing downstream
happens automatically.

---

## Resume graph

`app/agents/resume_graph.py`

```
START → analyze_jd → tailor → provenance_guard → ats_analysis → persist → END
                                                                            ↑
                                                              human approval
```

| Node | LLM? | Does |
|---|---|---|
| `analyze_jd` | optional | Ensure a cached analysis exists |
| `tailor` | optional | Deterministic re-rank, then optional rewrite |
| `provenance_guard` | **never** | Drop every untraceable claim |
| `ats_analysis` | no | Compatibility scoring |
| `persist` | no | Save as `DRAFT` |

`provenance_guard` is a separate node on purpose: the safety property holds even if `tailor` is
ever replaced. Export stays blocked until the user approves.

---

## LLM provider abstraction

`app/llm/` — Anthropic, OpenAI, Gemini, and `HeuristicProvider`.

`HeuristicProvider.available` is `False`, which is the whole trick: every caller checks
`client.available` and takes its deterministic branch. `Settings.effective_llm_provider` also falls
back to `heuristic` when the selected provider has no key, so a half-configured deployment behaves
like an unconfigured one rather than erroring.

Structured output is requested as **tool use** on Anthropic (schema-constrained) and as JSON mode on
OpenAI/Gemini, with a bracket-matching extractor as a final fallback.

`LLMClient` adds: content-addressed caching (7 days), 3 retries with exponential backoff, `ai_usage`
telemetry per call, and a monthly budget cap. When the cap is hit, `available` flips to `False` and
the product silently continues on the deterministic path.

Model routing: `LLM_FAST_MODEL` for extraction/classification, `LLM_STRONG_MODEL` for resume
tailoring.

---

## Degradation matrix

| Capability | With LLM | Without |
|---|---|---|
| JD analysis | LLM + heuristic merged | Section-aware taxonomy extraction |
| NL search | LLM filters merged over rules | Rule parser (LPA, batch year, cities, roles) |
| Match score | 85% deterministic + ≤8pt LLM adjustment | 100% deterministic |
| Match explanation | Model-written prose | Templated from matched/missing skills |
| Resume tailoring | Reordering + rewording | Reordering + templated summary |
| ATS analysis | identical | identical |
| Provenance guard | identical | identical |

Nothing is unavailable without a key — only wording quality and extraction recall differ. The UI
states this in a banner rather than hiding it.

---

## Prompt design

Each prompt has a JSON Schema and a versioned constant (`PROMPT_VERSION`), stored on the row it
produced so old outputs remain interpretable.

**JD analysis** — "Extract only what the job description actually states… If a field is not
mentioned, return an empty array." Requirements and preferences are kept separate because that
distinction materially changes the match score.

**Match review** — the model *reviews* an already-computed score. It may adjust by ±8 points and
must justify it. It cannot compute the score.

**Resume tailoring** — hard rules stated first: never introduce a skill, employer, title, degree or
metric not present in the supplied candidate data; never change what a bullet claims. Only wording.

Prompts are not user-controllable and are never returned by the API.

---

## Merge policy

`jd_analysis._merge` unions LLM and heuristic output, but **a skill the model calls "preferred"
is never promoted to "required"**. Under-claiming a requirement is the safer error: it shows up as
a missing skill rather than as an inflated match.

`matching._llm_pass` clamps the adjustment to ±8 and filters out any "strength" that credits the
candidate with a skill not in their profile.

---

## Observability

Every node runs inside `agent_run()`, writing an `agent_runs` row with truncated I/O, model, tokens,
cost, duration, retries and error. Nodes in one invocation share a `trace_id`.

Inspect at **Settings → Agent runs**, or:

```http
GET /api/v1/observability/agent-runs?agent=resume_tailoring
GET /api/v1/observability/agent-runs?trace_id=<hex>
GET /api/v1/observability/ai-usage?days=30
```

Telemetry failures never propagate — an observability bug must not break a user request.
