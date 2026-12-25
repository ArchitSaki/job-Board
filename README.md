# JobPilot

AI-powered job search, matching, resume tailoring and application tracking — built for a
final-year engineering student targeting AI/ML/GenAI/SDE roles in India, architected to support
multiple users later.

> **Two properties this project is built around**
>
> 1. **It never invents anything about you.** A code-level provenance guard verifies every line of
>    every generated resume against your profile and deletes what it cannot trace. Prompting is not
>    treated as a safety control.
> 2. **It works with no AI provider configured.** Every feature has a deterministic implementation.
>    Adding an API key improves wording and recall; it is never required.

---

## Contents

- [What it does](#what-it-does)
- [Architecture](#architecture)
- [Quick start (Docker)](#quick-start-docker)
- [Quick start (no Docker)](#quick-start-no-docker)
- [Environment variables](#environment-variables)
- [Job sources](#job-sources)
- [Testing](#testing)
- [Project layout](#project-layout)
- [Limitations](#limitations)
- [Documentation](#documentation)

---

## What it does

```
DISCOVER → NORMALIZE → DEDUPLICATE → ANALYSE JD → MATCH → RANK
    → [you review] → TAILOR RESUME → GUARD → ATS → [you approve]
    → [you apply on the employer's site] → TRACK → ANALYTICS
```

| Capability | How it works |
|---|---|
| **Job discovery** | 8 connectors over public, documented APIs (company boards + aggregators) |
| **Normalization** | Deterministic parsing of salary (LPA-aware), experience, batch year, remote mode |
| **Deduplication** | URL canonicalisation, content hashing, fuzzy company/title matching → “Found on 3 sources” |
| **JD analysis** | Section-aware extraction into a strict schema; LLM adds recall when configured |
| **Matching** | 7 weighted deterministic components + optional LLM review bounded to ±8 points |
| **Ranking** | Match score blended with freshness, pay transparency and first-party-source preference |
| **Resume tailoring** | Reorders and rewords **your own** verified content, then runs the provenance guard |
| **Compatibility analysis** | Keyword / section / formatting / relevance scoring, with an explicit disclaimer |
| **Application tracking** | Kanban board with drag-and-drop, event timeline, interviews, reminders |
| **Analytics** | Funnel and conversion rates, every one carrying its sample size |
| **Observability** | Per-node agent run log with I/O, tokens, latency, cost; AI spend dashboard and budget cap |

### Human-in-the-loop

These actions **always** require an explicit confirmation and are written to `audit_logs`:

- approving a tailored resume (export is blocked until then)
- recording that you applied — **JobPilot never submits an application for you**
- editing candidate facts in your profile

---

## Architecture

```
┌──────────────────────┐         ┌───────────────────────────┐
│  apps/web            │  REST   │  apps/api                 │
│  Next.js 15 · TS     │────────▶│  FastAPI · Pydantic v2    │
│  Tailwind · TanStack │   JWT   │  SQLAlchemy 2 · Alembic   │
└──────────────────────┘         └────┬─────────┬────────┬───┘
                                      │         │        │
                         ┌────────────▼─┐  ┌────▼───┐ ┌──▼──────────────┐
                         │ PostgreSQL16 │  │ Redis  │ │ Public job APIs │
                         │  + pgvector  │  │ broker │ │  (rate limited) │
                         └──────────────┘  └───┬────┘ └─────────────────┘
                                               │
                                     ┌─────────▼─────────┐
                                     │ Celery worker+beat│
                                     └───────────────────┘
```

Layering is strict: `routers → services → models`. Business logic lives in `services/` so the
Celery workers and LangGraph nodes reuse exactly the same code paths as the HTTP API.

See [docs/architecture.md](docs/architecture.md).

---

## Quick start (Docker)

Requires Docker Desktop.

```bash
cp .env.example .env

# Generate a real secret (required — compose refuses to start without it)
python -c "import secrets; print('JWT_SECRET=' + secrets.token_urlsafe(48))" >> .env

docker compose up --build
```

| Service | URL |
|---|---|
| Web app | http://localhost:3000 |
| API docs (OpenAPI) | http://localhost:8000/docs |
| Health probe | http://localhost:8000/health |

Migrations run automatically on API start. Then:

1. Open http://localhost:3000 and **create an account** (the first account is the instance owner).
2. Fill in **Profile** — this is the source of truth for every resume claim.
3. Set **Preferences** (target roles, cities, minimum pay, graduation year).
4. Click **Find new jobs** on the dashboard.

Optional demo data (clearly labelled fake, `source` prefixed `demo-`):

```bash
docker compose exec api docker-entrypoint.sh seed --reset
# login: demo@jobpilot.com / DemoPass!23
```

---

## Quick start (no Docker)

A fully supported mode — uses SQLite and runs background tasks inline.

```bash
# ---- API ----
cd apps/api
python -m venv .venv
.venv/Scripts/activate            # Windows;  source .venv/bin/activate on macOS/Linux
pip install -e ".[dev]"

export DATABASE_URL="sqlite:///./jobpilot.db"   # set/$env: on Windows
export JWT_SECRET="$(python -c 'import secrets;print(secrets.token_urlsafe(48))')"

alembic upgrade head
python -m app.scripts.seed          # optional demo data
uvicorn app.main:app --reload --port 8000
```

```bash
# ---- Web (second terminal) ----
cd apps/web
npm install
echo "NEXT_PUBLIC_API_URL=http://localhost:8000" > .env.local
npm run dev
```

With `REDIS_URL` empty, `enqueue()` runs tasks on a background thread instead of Celery; the HTTP
contract is identical, so the UI behaves the same.

---

## Environment variables

Full list with comments in [`.env.example`](.env.example). The ones that matter:

| Variable | Default | Notes |
|---|---|---|
| `DATABASE_URL` | SQLite | PostgreSQL required in production |
| `REDIS_URL` | empty | Empty ⇒ background tasks run inline |
| `JWT_SECRET` | dev value | **Required** in production; boot fails on a placeholder |
| `ALLOW_REGISTRATION` | `true` | Set `false` after creating your account |
| `LLM_PROVIDER` | `heuristic` | `anthropic` \| `openai` \| `gemini` \| `heuristic` |
| `ANTHROPIC_API_KEY` etc. | empty | Only the selected provider's key is needed |
| `AI_MONTHLY_BUDGET_USD` | `10` | Hard cap; beyond it, features fall back to deterministic |
| `EMBEDDING_PROVIDER` | `hashing` | `hashing` is offline and free |
| `JOB_SOURCES_ENABLED` | see file | Comma-separated connector slugs |
| `GREENHOUSE_BOARDS` | empty | Company board tokens to poll — **highest-signal source** |
| `MIN_SAMPLE_SIZE` | `8` | Below this, analytics rates are flagged unreliable |

Secrets are read from the environment only. `/api/v1/system/config` deliberately reports whether a
key is configured, never its value.

---

## Job sources

| Slug | Source | Key needed |
|---|---|---|
| `greenhouse` | Company boards on Greenhouse | No — set `GREENHOUSE_BOARDS` |
| `lever` | Company boards on Lever | No — set `LEVER_COMPANIES` |
| `ashby` | Company boards on Ashby | No — set `ASHBY_ORGS` |
| `remotive` | Remotive public API | No |
| `arbeitnow` | Arbeitnow job-board API | No |
| `jobicy` | Jobicy remote-jobs API | No |
| `remoteok` | RemoteOK public feed | No (attribution preserved) |
| `adzuna` | Adzuna — good India coverage | Yes (free tier) |

**Compliance:** only official JSON endpoints are called. No CAPTCHA solving, no login bypass, no
anti-bot circumvention, no scraping of prohibited content. Requests are rate limited client-side,
`Retry-After` is honoured, and a circuit breaker backs off failing sources.
See [docs/job-sources.md](docs/job-sources.md).

> For Indian roles specifically, configure `GREENHOUSE_BOARDS` / `LEVER_COMPANIES` /
> `ASHBY_ORGS` with companies you actually want. The open aggregators skew remote/global.

---

## Testing

```bash
cd apps/api
pytest -q                       # 175 tests
ruff check app tests            # lint
black --check app tests         # formatting
mypy app                        # types (advisory)

cd ../web
npx tsc --noEmit                # typecheck
npm run build                   # production build
```

The most important tests are in `tests/test_resume_safety.py`, including the two scenarios the
specification names explicitly:

- candidate has Python + RAG, JD demands Python + RAG + **AWS** → AWS is reported *missing* and is
  never claimed anywhere;
- an LLM-invented skill added to a resume is **rejected** by the guard and recorded.

---

## Project layout

```
apps/
  api/                 FastAPI backend
    app/
      agents/          LangGraph graphs (discovery, resume)
      api/v1/routers/  HTTP layer
      core/            config, security, logging, cache, errors, middleware
      db/              engine, session, portable column types
      llm/             provider abstraction, embeddings, pricing, budget
      models/          SQLAlchemy models (27 tables)
      schemas/         Pydantic contracts
      services/        all business logic
      sources/         job-board connectors
      workers/         Celery app, tasks, queue abstraction
    alembic/           migrations
    tests/
  web/                 Next.js frontend (13 pages)
docs/
docker-compose.yml
```

---

## Limitations

Stated plainly, because the alternative is misleading:

1. **“ATS score” is an estimate.** It is a keyword/section/formatting analysis, not a simulation of
   any employer's applicant tracking system. The UI calls it *resume compatibility*.
2. **Default embeddings are lexical, not semantic.** `hashing` is a bag-of-words embedder. Set
   `EMBEDDING_PROVIDER=openai|gemini` for true semantic similarity.
3. **Sparse job descriptions inflate match scores.** When a posting lists few requirements there is
   little to fail on. See [docs/improvements.md](docs/improvements.md) §1.
4. **Coverage depends on configuration.** With only the open aggregators enabled you get mostly
   remote/global roles. India-specific coverage comes from company boards and Adzuna.
5. **Analytics need volume.** Below `MIN_SAMPLE_SIZE` applications, every rate is explicitly marked
   unreliable rather than presented as a finding.
6. **Single-user hardened, multi-user structured.** Every table is user-scoped, but there are no
   organisations, roles or sharing.
7. **No automated applying, by design.** JobPilot opens the employer's page; you apply.

---

## Documentation

| Document | Contents |
|---|---|
| [architecture.md](docs/architecture.md) | Components, layering, request/data flow |
| [database.md](docs/database.md) | Every table and column |
| [api.md](docs/api.md) | Endpoint reference |
| [agents.md](docs/agents.md) | LangGraph graphs, prompts, degradation behaviour |
| [job-sources.md](docs/job-sources.md) | Connectors and compliance rules |
| [resume-safety.md](docs/resume-safety.md) | How the provenance guard works |
| [development.md](docs/development.md) | Local workflow, conventions, adding a source |
| [deployment.md](docs/deployment.md) | Production checklist |
| [implementation-plan.md](docs/implementation-plan.md) | Original plan and design decisions |
| [improvements.md](docs/improvements.md) | Prioritised roadmap of known gaps |
