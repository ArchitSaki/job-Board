# Development

## Setup

```bash
# API
cd apps/api
python -m venv .venv
.venv/Scripts/activate                 # source .venv/bin/activate on macOS/Linux
pip install -e ".[dev]"

export DATABASE_URL="sqlite:///./jobpilot.db"
export JWT_SECRET="$(python -c 'import secrets;print(secrets.token_urlsafe(48))')"
alembic upgrade head
uvicorn app.main:app --reload --port 8000
```

```bash
# Web
cd apps/web
npm install
echo "NEXT_PUBLIC_API_URL=http://localhost:8000" > .env.local
npm run dev
```

Optional extras: `pip install -e ".[llm]"` installs the Anthropic/OpenAI/Gemini SDKs. Without them
the app still runs — the imports are lazy and the provider reports itself unavailable.

## Checks

```bash
cd apps/api
pytest -q                        # 175 tests, ~30s
pytest tests/test_resume_safety.py -v
pytest --cov=app --cov-report=term-missing
ruff check app tests --fix
black app tests
mypy app                         # advisory

cd ../web
npx tsc --noEmit
npm run build
```

Run all of these before considering a change done.

## Demo data

```bash
cd apps/api
python -m app.scripts.seed --reset     # login demo@jobpilot.local / DemoPass!23
python -m app.scripts.seed --clear-only
```

Every seeded job's `source` starts with `demo-`, and `raw_job_data` carries an explicit warning, so
demo rows can always be told apart from real ingested postings. The script refuses to run with
`APP_ENV=production`.

Two of the six demo jobs are the same posting on two sources, which exercises the deduplication path
and the "Found on 2 sources" badge.

## Conventions

**Business logic goes in `services/`.** Routers validate, authorise and delegate. A router that
grows an `if` about domain rules is a bug — the workers and agents call the same services and would
miss it.

**Deterministic first.** Add an LLM only when a rule cannot do the job. If you do add one, the
caller must still work when `client.available` is `False`.

**Comments explain *why*.** The code already says what it does.

**Errors degrade.** External calls (LLM, job APIs, Redis, embeddings) catch broadly and fall back.
Telemetry failures must never break a user request.

**Tests assert behaviour, not implementation.** `test_resume_safety.py` is the reference: it asserts
that AWS is never claimed, not that a particular function was called.

## Common tasks

### Add a skill to the taxonomy
`app/services/taxonomy.py` → append a `SkillEntry`. It immediately improves extraction, matching and
ATS scoring. Set `ambiguous=True` if the name is also an ordinary English word, and give it
unambiguous aliases (see `Go`, `C`, `R`, `Express`).

### Add a job source
See [job-sources.md](job-sources.md#adding-a-source).

### Change match weights
Defaults in `matching.DEFAULT_WEIGHTS`; per-user overrides live in `preferences.match_weights` and
are editable at `/preferences`. Weights are normalised, so they need not sum to 1.

### Add an API endpoint
1. Schema in `app/schemas/`
2. Logic in `app/services/`
3. Route in `app/api/v1/routers/`
4. Type in `apps/web/src/lib/types.ts` and a method in `apps/web/src/lib/api.ts`
5. Test in `apps/api/tests/test_api.py`

### Add a background task
Decorate with `@register_task("name")` in `app/workers/tasks.py`, then `enqueue("name", **kwargs)`.
It runs under Celery when `REDIS_URL` is set and on a daemon thread otherwise — no caller changes.

### Add a migration
```bash
alembic revision --autogenerate -m "add x"   # then READ the generated file
alembic upgrade head
```
Autogenerate renders custom types as `app.db.types.GUID()` etc.; `alembic/script.py.mako` imports
`app.db.types` so those references resolve.

## Testing notes

Tests run on SQLite in a temp directory, with `LLM_PROVIDER=heuristic`, `JOB_SOURCES_ENABLED=""`
(no network) and rate limiting off. Every table is truncated between tests.

Fixtures: `user`, `auth_headers`, `profile` (Python + RAG, **deliberately no AWS**), `ai_job` (a JD
requiring Python + RAG + AWS), `job_factory`.

The AWS-shaped fixture is load-bearing — several safety tests assert the system never claims it.

Connector tests feed recorded payloads straight into `normalize_job`, so the suite is fast, offline
and still catches field-mapping regressions.

## Debugging

```bash
# What did the agents do?
curl -H "Authorization: Bearer $TOKEN" localhost:8000/api/v1/observability/agent-runs | jq

# What is actually configured?
curl -H "Authorization: Bearer $TOKEN" localhost:8000/api/v1/system/status | jq

# Are the job sources reachable?
curl -X POST -H "Authorization: Bearer $TOKEN" localhost:8000/api/v1/jobs/sources/health | jq
```

Every response carries `X-Request-ID`; the same ID appears on every structured log line for that
request. Set `LOG_LEVEL=DEBUG` for more.

If matching looks wrong, `job_matches.component_scores` and `weights_used` show exactly which
component produced the number.
