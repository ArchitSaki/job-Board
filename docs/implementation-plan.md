# Implementation Plan — JobPilot

AI-powered Job Search, Matching, Resume Tailoring and Application Tracking platform.

## 0. Repository inspection (Phase 0 result)

The repository was **empty** apart from `Claude.md` (the product specification).

- Existing technologies: none
- Existing functionality: none
- Reusable components: none
- Potential conflicts: none

Therefore this is a greenfield monorepo build. Nothing was overwritten.

## 1. Architecture

```
                      ┌───────────────────────────────┐
                      │      apps/web (Next.js 15)    │
                      │  App Router · TS · Tailwind   │
                      │  TanStack Query · RHF · Zod   │
                      └───────────────┬───────────────┘
                                      │ REST (JWT bearer)
                      ┌───────────────▼───────────────┐
                      │      apps/api (FastAPI)       │
                      │  Pydantic v2 · SQLAlchemy 2   │
                      │  Alembic · structlog          │
                      ├───────────────────────────────┤
                      │  routers → services → models  │
                      │  llm/  sources/  agents/      │
                      └───┬───────────┬───────────┬───┘
                          │           │           │
             ┌────────────▼──┐   ┌────▼─────┐  ┌──▼──────────────┐
             │ PostgreSQL 16 │   │  Redis   │  │  External job   │
             │  + pgvector   │   │ broker + │  │  source APIs    │
             └───────────────┘   │  cache   │  │ (public/permit) │
                                 └────┬─────┘  └─────────────────┘
                                      │
                            ┌─────────▼──────────┐
                            │ services/workers   │
                            │  Celery worker +   │
                            │  Celery beat       │
                            └────────────────────┘
```

### Layering rules

| Layer | Directory | May import |
|---|---|---|
| HTTP | `app/api/v1/routers` | schemas, services, deps |
| Domain | `app/services` | models, schemas, llm, sources, core |
| Agent | `app/agents` | services, llm, core |
| Integration | `app/sources`, `app/llm` | core, schemas |
| Persistence | `app/models`, `app/db` | core |
| Cross-cutting | `app/core` | — |

Routers never touch the ORM directly beyond simple reads; business rules live in services so
the Celery workers and the LangGraph nodes can reuse them.

## 2. Key engineering decisions (documented deviations / additions)

These are decisions made where the spec was ambiguous. Each was chosen for **the system must
actually work end-to-end** over architectural purity.

### D1 — The product is fully functional with **zero LLM API keys**
Principle 10 of the spec ("useful even if the AI provider is unavailable") is elevated to a hard
requirement. Every AI capability has a deterministic implementation:

| Capability | LLM path | Deterministic fallback |
|---|---|---|
| JD analysis | structured tool-call JSON | skills taxonomy + regex/rule extractor |
| Natural-language search | structured filter extraction | rule-based query parser |
| Match scoring | LLM reasoning component (15% of blend) | rule + keyword + semantic components (85%) renormalised |
| Resume tailoring | rewrite/reorder within provenance guard | deterministic relevance re-ranking + summary template |
| ATS analysis | suggestions text | full keyword/section/format scoring is deterministic already |

The provider is selected by `LLM_PROVIDER` = `anthropic|openai|gemini|heuristic`. `heuristic` is the
default so `docker compose up` yields a working product immediately.

### D2 — Embeddings degrade gracefully
`EMBEDDING_PROVIDER` = `openai|gemini|hashing`. `hashing` is a deterministic, offline,
L2-normalised token-hashing (bag-of-words, sublinear TF) embedder. It gives genuine lexical
similarity without network access. It is **not** claimed to be a semantic transformer model —
`docs/agents.md` states this explicitly.

### D3 — pgvector optional at the type layer
`app/db/types.py` defines a `Embedding` `TypeDecorator`: on PostgreSQL it binds to `pgvector.Vector`,
on SQLite it stores JSON. This lets the entire test suite and a no-Docker local run work on SQLite
while production uses real pgvector ANN indexes.

### D4 — Background execution abstraction
`app/workers/queue.py` exposes `enqueue(task, **kwargs)`. If `REDIS_URL` is reachable it dispatches
to Celery; otherwise it runs the task inline in a thread via FastAPI `BackgroundTasks`. The API
contract (202 + `agent_run_id` to poll) is identical either way, so the UI never changes behaviour.

### D5 — Job sources are public, documented, key-optional APIs
No scraping, no CAPTCHA/anti-bot circumvention, no authenticated-area access. Every connector honours
`robots.txt`-independent official JSON endpoints, sets a descriptive User-Agent, and is rate limited
client-side. See `docs/job-sources.md`.

### D6 — Resume safety is enforced by code, not by prompt
A `ProvenanceGuard` service verifies every generated bullet/skill against the candidate profile
*after* generation, using token-level containment plus a skills whitelist. Unverifiable claims are
**dropped** and recorded in `resume_versions.rejected_claims`. Prompting alone is never trusted.

### D7 — Single-user friendly, multi-user ready
All tables carry `user_id`; every query is scoped by the authenticated user via a repository helper.
Registration can be closed with `ALLOW_REGISTRATION=false` after the first account.

## 3. Database schema

See `docs/database.md` for the full column-level reference. Table inventory:

`users`, `candidate_profiles`, `education`, `experiences`, `skills`, `projects`, `certifications`,
`achievements`, `preferences`, `job_sources`, `jobs`, `job_duplicate_groups`, `job_analyses`,
`job_matches`, `saved_jobs`, `saved_searches`, `resumes`, `resume_versions`, `applications`,
`application_events`, `interviews`, `reminders`, `notifications`, `agent_runs`, `ai_usage`,
`audit_logs`, `ingestion_runs`.

All primary keys are UUIDv4. All tables have `created_at`/`updated_at` (timezone-aware UTC).

## 4. API design

Versioned under `/api/v1`. See `docs/api.md`. OpenAPI is served at `/docs`.

## 5. Agent graph (LangGraph)

```
START → discover → normalize → deduplicate → analyze_jd → match → rank → END(human review)
START → tailor_resume → provenance_guard → ats_analysis → END(human approval)
```

Two graphs rather than one: the discovery pipeline is a batch/cron workload, the resume pipeline is
per-job and interactive. Both persist an `agent_runs` row per node with token/cost/latency.

Deterministic nodes (`normalize`, `deduplicate`, `rank`, `provenance_guard`) contain **no LLM calls**.

## 6. Milestones

| Phase | Contents | Exit criteria |
|---|---|---|
| 0 | Inspection, plan, schema, API, graph design | this document |
| 1 | Monorepo, Docker, Postgres, Redis, FastAPI, Next.js, auth | login works, `/health` green |
| 2 | Candidate profile, master resume, preferences | profile CRUD + resume upload/parse |
| 3 | Job sources, ingestion, normalization, dedup | real jobs in DB from ≥3 sources |
| 4 | Search, filters, saved searches, job detail | NL search returns ranked jobs |
| 5 | JD analysis, hybrid matching, ranking | match scores + explanations |
| 6 | Resume tailoring, provenance guard, ATS, PDF/DOCX | approved resume exports |
| 7 | Applications, kanban, events, interviews, reminders | full pipeline drag-drop |
| 8 | Analytics + sample-size-aware insights | dashboard charts |
| 9 | Agent runs, AI usage/cost, structured logging | observability page |
| 10 | Tests, security, perf, docs, polish | green test suite, lint, typecheck, build |

## 7. Risks

| Risk | Mitigation |
|---|---|
| External job APIs change/rate-limit | connector `health_check()`, circuit breaker, per-source disable, ingestion never fails whole run |
| LLM unavailable or unfunded | heuristic provider (D1) |
| LLM fabricates resume content | ProvenanceGuard (D6) + tests |
| pgvector unavailable | `Embedding` TypeDecorator (D3) |
| Redis unavailable locally | inline queue fallback (D4) |
| Small sample sizes producing bogus analytics | every insight carries `sample_size` and is suppressed below `MIN_SAMPLE_SIZE` |
| Windows dev without Docker | SQLite + inline queue path is a first-class supported mode |

## 8. Assumptions

1. Target user is one person; multi-tenancy is structural, not operationally hardened (no org/roles).
2. "ATS score" is presented as **Resume Compatibility Analysis** — an estimate, never a guarantee.
3. Applications are **never** auto-submitted. The system only opens the employer's URL for the human.
4. Currency defaults to INR; salary normalisation converts LPA ↔ annual amounts.
5. Graduation-year eligibility parsing targets Indian campus-hiring phrasing ("2027 batch", "B.E./B.Tech").
