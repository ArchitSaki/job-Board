# Job sources

## Compliance rules

These are enforced in code, not just policy:

| Rule | Where |
|---|---|
| Only official, documented JSON endpoints are called | each connector |
| A descriptive, contactable `User-Agent` identifies the client | `sources/base.py` |
| Client-side rate limiting (default 1 req/s) | `RateLimiter` |
| `429`/`5xx` respected via `Retry-After`, capped at 30s | `JobSource._request` |
| Repeated failures open a circuit breaker for 5 minutes | `CircuitBreaker` |
| One bad record never fails a batch | `_normalize_many` |
| One bad source never fails a run | `ingest_from_source` |

**Never done:** CAPTCHA solving, login bypass, anti-bot circumvention, scraping HTML pages that
prohibit it, ignoring rate limits, or redistributing content beyond the user's own workspace.
`RemoteOK` asks consumers to credit the source, so `source_url` is always stored and always linked.

If a source's terms change, disable it in **Settings → Job sources** or remove its slug from
`JOB_SOURCES_ENABLED`.

---

## Connectors

### Company boards — highest signal

First-party postings: current, authoritative, and they link straight to the real application form.
Deduplication deliberately prefers these as the canonical record.

| Slug | Endpoint | Config |
|---|---|---|
| `greenhouse` | `boards-api.greenhouse.io/v1/boards/{token}/jobs?content=true` | `GREENHOUSE_BOARDS` |
| `lever` | `api.lever.co/v0/postings/{company}?mode=json` | `LEVER_COMPANIES` |
| `ashby` | `api.ashbyhq.com/posting-api/job-board/{org}` | `ASHBY_ORGS` |

```bash
GREENHOUSE_BOARDS=stripe,databricks,anthropic
LEVER_COMPANIES=netflix,plaid
ASHBY_ORGS=ramp,linear
```

Find the slug from the careers URL: `boards.greenhouse.io/**stripe**`,
`jobs.lever.co/**netflix**`, `jobs.ashbyhq.com/**ramp**`.

Notes:
- Greenhouse returns `content` as *entity-escaped* HTML — unescaped then stripped.
- Lever splits requirements into a `lists` array; all sections are concatenated so the JD is
  complete (otherwise skill extraction would miss the requirements entirely).
- Ashby exposes `descriptionPlain`, preferred over the HTML variant.

### Aggregators — no key required

| Slug | Endpoint | Notes |
|---|---|---|
| `remotive` | `remotive.com/api/remote-jobs` | Remote roles; supports `search` |
| `arbeitnow` | `arbeitnow.com/api/job-board-api` | Paginated; filtered client-side |
| `jobicy` | `jobicy.com/api/v2/remote-jobs` | Region slugs only — see below |
| `remoteok` | `remoteok.com/api` | First array element is a legal notice; attribution preserved |

**Jobicy regions.** `geo` accepts region slugs (`apac`, `emea`, `europe`, `uk`, `usa`, `canada`,
`latam`, `anywhere`), not countries — `geo=india` returns HTTP 400. The connector maps
India/Asia/Singapore/Australia → `apac` and drops anything unrecognised.

### Keyed

| Slug | Endpoint | Config |
|---|---|---|
| `adzuna` | `api.adzuna.com/v1/api/jobs/{country}/search/{page}` | `ADZUNA_APP_ID`, `ADZUNA_APP_KEY`, `ADZUNA_COUNTRY=in` |

Free tier from <https://developer.adzuna.com>. The best single source for **India-based on-site**
roles, which the open aggregators barely cover.

---

## Live status (verified 2026-08-18)

| Source | Health | Result |
|---|---|---|
| `remotive` | ✅ | 12 jobs for `python` |
| `jobicy` | ✅ | 23 jobs |
| `arbeitnow` | ✅ | 23 jobs |
| `remoteok` | ✅ | responds; feed is broad and noisy |
| `greenhouse` / `lever` / `ashby` | ⚙️ | need board slugs configured |
| `adzuna` | ⚙️ | needs API credentials |

A full run ingested **58 jobs, detected 4 duplicates and scored 56 matches in 16.5 seconds**.

---

## Skill extraction quality

Aggregator `tags` are noisy — Remotive returns `apple`, `chat`, `wordpress` on an AI Engineer
posting; RemoteOK returns `exec`, `medical`, `admin`. Feeding those straight through would pollute
matching.

`normalization._merge_skills` therefore:
1. maps each connector tag through the curated taxonomy, **discarding anything unrecognised**;
2. unions that with skills extracted from the title and description;
3. caps the result at 40.

Skill names that are also ordinary English words (`Go`, `C`, `R`, `Express`, `Spark`, `Testing`,
`Monitoring`) are marked `ambiguous=True` and match **only** via unambiguous aliases — `golang`,
`c/c++`, `r programming`, `express.js`. Before this, a "Shop Assistant" posting was tagged with
C and C++, and an aviation job with Express.

Trade-off: precision over recall. A missed skill is a smaller problem than a fabricated one.

---

## Adding a source

1. Subclass `JobSource` in `app/sources/`:

```python
class MyBoardSource(JobSource):
    slug = "myboard"
    name = "My Board"
    description = "What it covers and any attribution requirement."
    homepage = "https://myboard.example"
    health_url = "https://api.myboard.example/jobs?limit=1"

    @property
    def is_configured(self) -> bool:
        return bool(settings.myboard_token)     # if it needs config

    def search_jobs(self, query="", location="", limit=100) -> list[NormalizedJob]:
        payload = self.get_json(self.API_URL, params={"q": query, "limit": limit})
        return self._normalize_many(payload.get("jobs", []), limit)

    def normalize_job(self, raw: dict) -> NormalizedJob | None:
        if not raw.get("id") or not raw.get("company"):
            return None                          # skip unusable records
        return NormalizedJob(external_id=str(raw["id"]), source=self.slug, ...)
```

Map only what the API actually provides — `enrich_job` derives remote type, seniority, salary,
experience, batch year, skills and country from the text.

2. Register it in `app/sources/registry.py`.
3. Add its slug to `JOB_SOURCES_ENABLED`.
4. Add a `normalize_job` test in `tests/test_sources.py` using a recorded payload — no network.
5. **Check the provider's terms** before enabling it by default.
