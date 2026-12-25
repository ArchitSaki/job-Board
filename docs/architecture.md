# Architecture

## System

```
┌───────────────────────────────┐
│  apps/web — Next.js 15        │
│  App Router · TypeScript      │
│  Tailwind · TanStack Query    │
│  React Hook Form · Zod        │
│  Recharts · dnd-kit           │
└───────────────┬───────────────┘
                │ REST /api/v1 · JWT bearer
┌───────────────▼───────────────────────────────────┐
│  apps/api — FastAPI                               │
│                                                   │
│  api/v1/routers  ← HTTP, validation, auth         │
│        ↓                                          │
│  services/       ← ALL business logic             │
│        ↓                                          │
│  models/         ← SQLAlchemy 2.0                 │
│                                                   │
│  agents/  llm/  sources/  workers/  core/         │
└───┬───────────────┬──────────────┬────────────────┘
    │               │              │
┌───▼─────────┐ ┌───▼────┐ ┌───────▼───────────────┐
│ PostgreSQL  │ │ Redis  │ │ Public job-board APIs │
│ + pgvector  │ │ cache  │ │ rate limited + broken │
│             │ │ broker │ │ by circuit breaker    │
└─────────────┘ └───┬────┘ └───────────────────────┘
                    │
          ┌─────────▼──────────┐
          │ Celery worker/beat │
          └────────────────────┘
```

## Layering

| Layer | Directory | May import | Rule |
|---|---|---|---|
| HTTP | `api/v1/routers` | schemas, services, deps | No business logic |
| Domain | `services` | models, schemas, llm, sources, core | No FastAPI imports |
| Agents | `agents` | services, llm, core | Orchestration only |
| Integration | `sources`, `llm` | core, schemas | No DB writes except telemetry |
| Persistence | `models`, `db` | core | No business logic |
| Cross-cutting | `core` | — | Imports nothing from the app |

Business logic lives in `services/` so the HTTP API, Celery workers and LangGraph nodes all execute
the same code. A router that grows logic is a bug.

## Request flow — job discovery

```
POST /api/v1/jobs/discover
  → router: authenticate, audit-log the request
  → enqueue("discover_jobs")            Celery if REDIS_URL, else a daemon thread
  → 202 Accepted {task_id, executed_inline}

background:
  run_discovery()
    sync_source_registry()              ensure a row per connector
    for each enabled connector:
      search_jobs()                     rate limited, retried, circuit broken
      upsert_job()                      enrich_job() + build_job_fields()
      commit                            per-source, so one failure can't lose the batch
      post_process_jobs()
        deduplicate_job()               link cross-source duplicates
        embed_job()                     vector for semantic similarity
        analyze_job()                   cached JD analysis
        upsert_match()                  score + rank
    write ingestion_runs row
    create notifications
```

Every stage is fault-isolated: a failing source, a malformed posting or an unavailable LLM degrades
that item only. `IngestionRun` records what happened either way.

## Request flow — resume tailoring

```
POST /api/v1/resumes/tailor/sync
  → run_resume_graph()
      analyze_jd        cached JD analysis
      tailor            deterministic re-rank → optional LLM rewrite
      provenance_guard  ← hard gate, always runs
      ats_analysis      compatibility scoring
      persist           saved as DRAFT
  → 200 {resume_version_id, ats_score, rejected_claims}

POST /api/v1/resumes/versions/{id}/approve   {confirm: true}   ← human gate
POST /api/v1/resumes/versions/{id}/export    {format: "pdf"}   ← refused before approval
```

## Key decisions

### Synchronous SQLAlchemy
FastAPI runs `def` endpoints in a threadpool, so the same session code is reusable verbatim from
Celery workers and CLI scripts. One data-access stack, not two.

### Portable column types
`db/types.py` defines `GUID`, `JSONBType`, `Embedding` and `UTCDateTime` as `TypeDecorator`s that
resolve to native PostgreSQL types (`uuid`, `jsonb`, `vector`, `timestamptz`) and to portable
equivalents on SQLite. This is what makes a no-Docker run and a fast test suite possible without a
second code path.

`UTCDateTime` exists because SQLite discards timezone information; normalising in the type layer
means application code never has to know which backend it is on.

### Degradation is structural, not incidental
`Settings.effective_llm_provider` returns `heuristic` when the selected provider has no key, so
`LLMClient.available` is `False` and every caller takes its deterministic branch. The same pattern
applies to embeddings (`hashing`), the queue (inline threads) and the cache (in-process LRU). There
is no configuration in which a missing dependency produces an error page.

### The LLM cannot dominate a score
`matching.compute_match` computes the deterministic blend first, then allows the model at most
±`LLM_MAX_ADJUSTMENT` (8) points. A hallucinating model cannot manufacture a strong match, and any
"strength" it writes that credits an unlisted skill is filtered out.

### Two graphs, not one
Discovery is a batch/cron workload; resume tailoring is per-job and interactive. Merging them would
force one to inherit the other's execution model. Both end at a human checkpoint by design.

## Observability

Every agent node runs inside `agent_run()`, which writes an `agent_runs` row with truncated input
and output payloads, model, token counts, estimated cost, duration, retry count and any error.
`ai_usage` records each individual LLM/embedding call. `audit_logs` records human-confirmed and
sensitive actions. All three are queryable from **Settings → Agent runs / AI usage**.

Logs are structured (`structlog`) and carry a request ID from the middleware plus the authenticated
user ID, so a single request can be traced end to end.
