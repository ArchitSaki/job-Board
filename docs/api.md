# API reference

Base URL `/api/v1`. Interactive docs at `/docs`, machine-readable schema at `/openapi.json` — those
are generated from the code and are always authoritative.

**104 operations across 79 paths.**

## Authentication

All endpoints except `/health`, `/api/v1/system/health`, `/api/v1/auth/register`,
`/api/v1/auth/login` and `/api/v1/auth/refresh` require:

```
Authorization: Bearer <access_token>
```

Access tokens last 60 minutes; refresh tokens 30 days. The web client refreshes automatically on a
401 and de-duplicates concurrent refresh attempts.

## Error envelope

Every error — validation, domain, database, unhandled — returns the same shape:

```json
{
  "error": {
    "code": "validation_error",
    "message": "The request payload is invalid.",
    "detail": [{ "field": "email", "message": "value is not a valid email address" }]
  },
  "request_id": "3f2a91c4e8b7..."
}
```

| Status | Code | Meaning |
|---|---|---|
| 400 | `app_error`, `invalid_credentials`, `invalid_token` | Bad request or wrong credentials |
| 401 | `http_error` | Missing/expired token |
| 403 | `forbidden` | Registration closed, account disabled |
| 404 | `not_found` | Absent, or owned by another user |
| 409 | `conflict` | Duplicate email or unique-constraint violation |
| 422 | `validation_error` | Schema failure **or a refused human-in-the-loop action** |
| 429 | `rate_limited` | Rate limit; `Retry-After` header set |
| 5xx | `database_error`, `internal_error` | Details only outside production |

Ownership violations return **404, not 403**, so the API does not disclose that another user's
record exists.

## Rate limits

120 requests/minute per IP by default (`RATE_LIMIT_PER_MINUTE`); 10/minute on `/auth/login` and
`/auth/register`. Responses carry `X-RateLimit-Limit` and `X-RateLimit-Remaining`.

## Conventions

- **Pagination** — `?page=1&page_size=20`; responses are `{items, total, page, page_size}`.
- **Background work** — returns `202` with `{task_id, executed_inline, message}`. `executed_inline`
  is `true` when no Redis broker is configured.
- **Timestamps** — ISO-8601 UTC.
- **IDs** — UUIDv4.

---

## Endpoints

### auth
| Method | Path | Notes |
|---|---|---|
| `POST` | `/api/v1/auth/register` | First account becomes the instance owner |
| `POST` | `/api/v1/auth/login` | Identical error for unknown email and wrong password |
| `POST` | `/api/v1/auth/refresh` | An access token is rejected here |
| `GET` | `/api/v1/auth/me` | |
| `POST` | `/api/v1/auth/change-password` | Audit-logged |

### profile
The source of truth for every resume claim. All writes are audit-logged with `human_confirmed=true`.

| Method | Path |
|---|---|
| `GET` `PUT` | `/api/v1/profile` |
| `GET` | `/api/v1/profile/completeness` |
| `GET` `PUT` | `/api/v1/profile/preferences` |
| `GET` `POST` | `/api/v1/profile/education` · `/experience` · `/skills` · `/projects` · `/certifications` · `/achievements` |
| `PUT` `DELETE` | `…/{item_id}` for each collection |
| `POST` | `/api/v1/profile/skills/bulk` |

Updating preferences re-scores existing matches in the background.

### jobs
| Method | Path | Notes |
|---|---|---|
| `GET` | `/api/v1/jobs` | Query-param filters |
| `POST` | `/api/v1/jobs/search` | Full `JobSearchFilters` body |
| `POST` | `/api/v1/jobs/search/natural` | NL query → filters → results, with the interpretation |
| `POST` | `/api/v1/jobs/search/parse` | Preview the interpretation without running it |
| `POST` | `/api/v1/jobs/discover` | `202`; starts an ingestion run |
| `GET` | `/api/v1/jobs/ingestion-runs` | |
| `GET` `PATCH` | `/api/v1/jobs/sources`, `/sources/{slug}` | Enable/disable a connector |
| `POST` | `/api/v1/jobs/sources/health` | Live reachability probe |
| `GET` `POST` `DELETE` | `/api/v1/jobs/saved-searches[/{id}]` | |
| `GET` | `/api/v1/jobs/saved` | |
| `GET` | `/api/v1/jobs/{job_id}` | Includes match, analysis, duplicate info |
| `POST` | `/api/v1/jobs/{job_id}/analyze` | `?force=true` bypasses the cache |
| `POST` | `/api/v1/jobs/{job_id}/match` | |
| `GET` | `/api/v1/jobs/{job_id}/duplicates` | |
| `POST` `DELETE` | `/api/v1/jobs/{job_id}/save` | |

Natural-language search example:

```json
POST /api/v1/jobs/search/natural
{ "query": "AI/ML fresher jobs in Pune and Bangalore paying at least 8 LPA" }
```

```json
{
  "parsed": {
    "filters": {
      "roles": ["AI Engineer", "ML Engineer"],
      "locations": ["Bangalore", "Pune"],
      "min_salary": 800000,
      "max_experience_years": 1.0
    },
    "parser": "rules",
    "interpretation": "Searching roles: AI Engineer, ML Engineer; locations: Bangalore, Pune; minimum pay: 8 LPA; experience up to 1 years."
  },
  "results": { "items": [...], "total": 1, "page": 1, "page_size": 20 }
}
```

### resumes
| Method | Path | Notes |
|---|---|---|
| `GET` `POST` | `/api/v1/resumes` | |
| `GET` | `/api/v1/resumes/master` | Auto-generates from the profile if absent |
| `POST` | `/api/v1/resumes/generate` | Rebuild master from the profile |
| `PUT` | `/api/v1/resumes/{resume_id}` | Edits are re-verified by the guard |
| `POST` | `/api/v1/resumes/upload` | Returns **suggestions only** — nothing is written to your profile |
| `POST` | `/api/v1/resumes/tailor` | `202`, background |
| `POST` | `/api/v1/resumes/tailor/sync` | Runs the graph inline, returns the version |
| `GET` | `/api/v1/resumes/versions[/{id}]` | |
| `PUT` | `/api/v1/resumes/versions/{id}` | **Revokes approval** |
| `POST` | `/api/v1/resumes/versions/{id}/approve` | Requires `{"confirm": true}` |
| `POST` | `/api/v1/resumes/versions/{id}/export` | **422 until approved** |
| `POST` | `/api/v1/resumes/master/export` | No gate — your own content |
| `POST` | `/api/v1/resumes/analyze` | Compatibility report |
| `GET` | `/api/v1/resumes/stats` | |

### applications, interviews, reminders
| Method | Path | Notes |
|---|---|---|
| `GET` `POST` | `/api/v1/applications` | |
| `GET` | `/api/v1/applications/board` | Kanban lanes + terminal lanes |
| `POST` | `/api/v1/applications/board/reorder` | `{status, application_ids[]}` |
| `GET` | `/api/v1/applications/today` | "Today's actions" |
| `GET` `PATCH` `DELETE` | `/api/v1/applications/{id}` | |
| `POST` | `/api/v1/applications/{id}/applied` | Requires `{"confirm": true}` |
| `GET` `POST` | `/api/v1/applications/{id}/events` | |
| `POST` | `/api/v1/applications/{id}/notes` | |
| `GET` `POST` | `/api/v1/interviews` · `/api/v1/reminders` | |
| `PATCH` `DELETE` | `…/{id}` | |

`POST /applications/{id}/applied` with `confirm: false` returns **422**:

> Confirmation required. JobPilot does not submit applications for you — apply on the employer's
> site, then confirm here.

### analytics & observability
| Method | Path |
|---|---|
| `GET` | `/api/v1/dashboard` |
| `GET` | `/api/v1/analytics` |
| `GET` | `/api/v1/analytics/interviews` |
| `GET` `POST` | `/api/v1/notifications`, `/{id}/read`, `/read-all` |
| `GET` | `/api/v1/observability/agent-runs[/{id}]` |
| `GET` | `/api/v1/observability/ai-usage[/calls]` |

Every analytics rate carries `sample_size` and `is_significant`. Below `MIN_SAMPLE_SIZE` the UI
renders it as "not enough data yet" rather than as a finding.

### system
| Method | Path | Auth |
|---|---|---|
| `GET` | `/health` | public |
| `GET` | `/api/v1/system/health` | public |
| `GET` | `/api/v1/system/status` | required |
| `GET` | `/api/v1/system/config` | required — reports *whether* keys are set, never their values |
