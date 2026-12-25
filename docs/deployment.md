# Deployment

## Pre-flight checklist

The API **refuses to start** with `APP_ENV=production` if any of these fail
(`Settings.validate_production`):

- [ ] `JWT_SECRET` is a strong random value, ≥32 chars, not a placeholder
- [ ] `DATABASE_URL` points at PostgreSQL, not SQLite
- [ ] `CORS_ORIGINS` is an explicit list, not `*`

Also do, though they are not enforced:

- [ ] `ALLOW_REGISTRATION=false` once your account exists
- [ ] `REDIS_URL` set, so background work is durable rather than in-process
- [ ] `AI_MONTHLY_BUDGET_USD` set to a number you are willing to spend
- [ ] TLS terminated in front of the API (it sets HSTS in production)
- [ ] `pg_dump` backups scheduled
- [ ] `STORAGE_DIR` on a persistent volume — exported resumes live there

```bash
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

## Docker Compose

```bash
cp .env.example .env
# edit .env: APP_ENV=production, JWT_SECRET, CORS_ORIGINS, NEXT_PUBLIC_API_URL
docker compose up -d --build
docker compose ps
curl -fsS http://localhost:8000/health
```

Services: `postgres` (pgvector/pg16), `redis`, `api`, `worker`, `beat`, `web`.

The API container applies migrations on start; `worker` and `beat` wait for it rather than racing to
migrate concurrently.

`NEXT_PUBLIC_API_URL` is baked in at **build** time — Next.js inlines `NEXT_PUBLIC_*`. Changing it
requires `docker compose build web`, not just a restart.

## Scheduled work

`beat` runs:

| Job | Schedule |
|---|---|
| Saved-search alerts (discovery) | 06:00 and 18:00 UTC |
| Reminder → notification dispatch | hourly |
| Source health checks | every 6 hours |
| Expire stale jobs | 03:30 UTC daily |

## Operations

```bash
docker compose logs -f api worker
docker compose exec api alembic upgrade head
docker compose exec api docker-entrypoint.sh seed --reset      # non-production only
docker compose exec postgres pg_dump -U jobpilot jobpilot > backup-$(date +%F).sql
docker compose exec -T postgres psql -U jobpilot jobpilot < backup.sql
```

Health endpoints: `/health` (liveness) and `/api/v1/system/health` (reports database and cache
backend). The API container has a `HEALTHCHECK` on the former.

## Scaling notes

Sized for one user. Before running multi-instance:

1. **Rate limiting is per-process** without Redis. With `REDIS_URL` set it is shared — keep it set.
2. **File storage is local.** Move exports to S3 before running more than one API replica.
3. **Sessions are stateless** (JWT), so the API scales horizontally — but see revocation below.
4. **Run one `beat`.** Multiple schedulers duplicate every scheduled job.
5. **pgvector ANN index** — add one when the corpus is large:
   ```sql
   CREATE INDEX CONCURRENTLY ix_jobs_embedding
     ON jobs USING hnsw (embedding vector_cosine_ops);
   ```

## Security posture

Implemented: bcrypt (cost 12), JWT access/refresh with type separation, per-IP rate limiting with a
stricter auth limit, security headers (`X-Content-Type-Options`, `X-Frame-Options`,
`Referrer-Policy`, `Permissions-Policy`, HSTS in production), Pydantic validation on every input,
parameterised queries throughout, magic-byte file-type validation with a size cap, ownership checks
returning 404 rather than 403, secrets never returned by any endpoint, and audit logging of
human-confirmed actions.

**Known gaps** — see [improvements.md](improvements.md) §10:

- No refresh-token revocation list; logout is client-side, so a stolen refresh token stays valid
  until it expires (30 days by default — shorten `REFRESH_TOKEN_TTL_DAYS` if that matters).
- No CSRF tokens. Not needed as built (bearer tokens in `localStorage`, no cookie auth); it would be
  needed if you switch to cookie sessions.
- No account lockout after repeated failures — only rate limiting.

## Troubleshooting

| Symptom | Check |
|---|---|
| API exits at startup | Read the log: `validate_production` prints exactly which setting is wrong |
| `database_unreachable` | `docker compose ps postgres`, then `DATABASE_URL` |
| Jobs never appear | `POST /api/v1/jobs/sources/health`; open aggregators skew remote/global — configure company boards |
| Tasks never run | `docker compose logs worker`; without `REDIS_URL` they run in-process and die with the API |
| Everything says "deterministic mode" | Expected with no LLM key. Confirm at `/api/v1/system/config` |
| Match scores all similar | Profile likely thin — check `/api/v1/profile/completeness` |
