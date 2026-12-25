# Database

PostgreSQL 16 + pgvector in production; SQLite for tests and no-Docker local runs. **27 tables**,
UUIDv4 primary keys, timezone-aware UTC timestamps throughout.

Migrations: `cd apps/api && alembic upgrade head` (run automatically by the API container).

## Portable types

`app/db/types.py` keeps one schema working on both backends:

| Type | PostgreSQL | SQLite |
|---|---|---|
| `GUID` | `uuid` | `CHAR(32)` hex |
| `JSONBType` | `jsonb` | `JSON` |
| `Embedding` | `vector(768)` (pgvector) | JSON array |
| `UTCDateTime` | `timestamptz` | `DATETIME`, normalised to UTC on read |

`UTCDateTime` exists because SQLite silently drops timezone info; normalising in the type layer
means no comparison in the app ever has to care which backend it is on.

---

## Tables

### Identity & profile

**`users`** — `email` (unique), `password_hash` (bcrypt, cost 12), `full_name`, `is_active`,
`is_superuser`, `last_login_at`. The first registered account becomes the owner.

**`candidate_profiles`** — one per user. Personal fields (name, email, phone, LinkedIn, GitHub,
portfolio, location, country, headline, summary) plus `years_of_experience`, derived from
`experiences` but user-overridable.

**`education`** — degree, branch, college, university, `graduation_year`, `start_year`, `cgpa`,
`cgpa_scale`, `percentage`, location, coursework.

**`experiences`** — company, title, location, `employment_type`, dates, `is_current`, and three JSON
arrays: `responsibilities`, `achievements`, `technologies`. These arrays are the raw material for
every resume bullet.

**`skills`** — `name`, `normalized_name` (indexed, used for deterministic matching), `category`,
`proficiency`, `years`, `is_verified`. **Only `is_verified=True` skills may appear on a resume.**
Unique on `(profile_id, name)`.

**`projects`** — name, description, architecture, technologies, responsibilities, outcomes,
`github_url`, `demo_url`.

**`certifications`**, **`achievements`** — supporting credentials.

**`preferences`** — one per profile. `target_roles`, `locations`, `remote_preference`, `min_salary`,
`salary_currency`, `max_experience_years`, `employment_types`, `excluded_companies`,
`graduation_year`, `match_weights` (per-component overrides), `disabled_sources`.

### Jobs

**`job_sources`** — connector registry: `slug`, `is_enabled`, `is_configured`, `requires_api_key`,
`last_health_ok`, `last_run_at`, `total_jobs_ingested`, `consecutive_failures`.

**`jobs`** — global (not user-scoped); only matches and saves are per-user.

| Group | Columns |
|---|---|
| Identity | `external_id`, `source`, `source_url`, `application_url`, `canonical_url` |
| Company | `company`, `company_normalized`, `company_logo`, `company_url` |
| Role | `title`, `title_normalized`, `description`, `description_hash` |
| Location | `location`, `location_normalized`, `country`, `remote_type` |
| Terms | `employment_type`, `seniority`, `experience_min/max`, `salary_min/max`, `salary_currency`, `salary_period` |
| Extracted | `skills`, `education_requirements`, `graduation_years` |
| Dates | `posting_date`, `closing_date`, `scraped_at` |
| State | `is_active`, `duplicate_of_id` |
| Payloads | `raw_job_data`, `normalized_job_data` |
| Vector | `embedding` |

Unique on `(source, external_id)`. Indexes on `(company_normalized, title_normalized)`,
`posting_date`, `(is_active, posting_date)`, `canonical_url`, `description_hash`.

The `*_normalized` columns are computed once at ingestion so deduplication and search never
normalise at query time.

**`job_duplicate_groups`** — `canonical_job_id`, `duplicate_job_ids[]`, `confidence`, `reason`,
`sources[]`. Powers "Found on 3 sources". Non-canonical jobs get `is_active=False` and
`duplicate_of_id` set — kept, never deleted, so provenance survives.

**`job_analyses`** — one per job, cached so the LLM runs at most once. Holds the structured schema
(`required_skills`, `preferred_skills`, `responsibilities`, `graduation_requirements`, …) plus
`analyzer` (`heuristic` / `llm` / `llm+heuristic`), `model` and `prompt_version`.

**`job_matches`** — per user+job. `match_score`, `rank_score`, `recommendation`, `confidence`,
`component_scores` (every component, 0–1), `weights_used`, `strengths`, `missing_requirements`,
`concerns`, `matched_skills`, `explanation`, `scorer`, `model`. Unique on `(user_id, job_id)`;
indexed on `(user_id, match_score)`.

Storing `component_scores` and `weights_used` is what makes a score inspectable after the fact.

**`saved_jobs`**, **`saved_searches`**, **`ingestion_runs`** — bookmarks, stored filters (with
`is_alert`), and a per-run audit record (`jobs_fetched/created/updated`, `duplicates_found`,
`matches_scored`, `duration_ms`, `error`).

### Resumes

**`resumes`** — master resume: `content` (structured `ResumeDocument`), `plain_text`, `embedding`.

**`resume_versions`** — one per tailoring run:

| Column | Purpose |
|---|---|
| `content`, `plain_text` | The tailored document |
| `provenance` | Accepted claims with `source_type`, `source_id`, similarity |
| `rejected_claims` | What the guard removed, and why |
| `changes` | Human-readable list of what tailoring did |
| `ats_score`, `ats_report` | Compatibility analysis |
| `generator`, `model`, `prompt_version` | Reproducibility |
| `approved_at` | **Null blocks export** |
| `exported_at`, `export_paths` | Export audit |

### Applications

**`applications`** — `status`, `board_position`, `applied_at`, `first_response_at`, `closed_at`,
`cover_letter`, `application_url`, `source`, referral fields, `notes`, `next_action[_date]`, and
`match_score_at_apply` — a snapshot so analytics stay stable when a job is later re-scored. Unique
on `(user_id, job_id)`.

**`application_events`** — append-only timeline: `event_type`, `from_status`, `to_status`, `title`,
`body`, `payload`, `occurred_at`.

**`interviews`** — type, `round_number`, `scheduled_at`, `duration_minutes`, mode, interviewer,
`questions[]`, `feedback`, `preparation_notes`, `result`. Denormalised company/role so an interview
can exist without a tracked application.

**`reminders`** — `reminder_type`, `title`, `notes`, `due_at`, `status`, `completed_at`. Indexed on
`(user_id, due_at, status)`.

**`notifications`** — in-app messages with `is_read`/`read_at`.

### Observability

**`agent_runs`** — per node: `trace_id`, `parent_run_id`, `agent`, `node`, `status`, truncated
`input_payload`/`output_payload`, `model`, `provider`, token counts, `estimated_cost_usd`,
`duration_ms`, `retries`, `error`.

**`ai_usage`** — per LLM/embedding call: provider, model, `call_type`, `operation`, tokens, cost,
`latency_ms`, `cache_hit`, `success`.

**`audit_logs`** — `action`, `entity_type`, `entity_id`, **`human_confirmed`**, `detail`,
`ip_address`, `request_id`. Every human-in-the-loop confirmation lands here.

---

## Conventions

- `ondelete="CASCADE"` for owned children; `SET NULL` where history should outlive the parent
  (`applications.resume_version_id`, `jobs.duplicate_of_id`).
- List/dict columns default to `list`/`dict`, never `NULL`, so application code never null-checks.
- Every user-scoped table carries `user_id` directly — no joins needed to enforce ownership.

## Migrations

```bash
alembic revision --autogenerate -m "description"   # review the generated file
alembic upgrade head
alembic downgrade -1
```

`alembic/env.py` takes the URL from `Settings`, so a migration can never target a different database
from the app. `render_as_batch` is enabled on SQLite for ALTER TABLE support.
