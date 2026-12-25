# Improvements roadmap

Everything below is a **known gap in the shipped system**, not speculation. Items marked
*(observed)* were seen in a real run against live job APIs on 2026-08-18 (58 jobs ingested from
Remotive, Jobicy and Arbeitnow).

Priority key — **P0** materially wrong output · **P1** materially better product · **P2** polish.

---

## 1. Sparse job descriptions inflate match scores — **P0** *(observed)*

**What happened.** A posting titled *“Face Deduplication Collection”* (a data-collection gig, not an
engineering role) scored **83.8 / STRONG-ish APPLY**. Its JD listed almost no requirements, so:

- `score_skills` had one extracted skill and matched it → ~1.0
- `missing_requirements` was empty → nothing to penalise
- `salary`, `location`, `preference` all returned their neutral defaults (0.6–1.0)

A posting that says nothing therefore scores like a posting that matches perfectly.

**Fix.** Add an *evidence* factor to the final score:

```python
evidence = min(1.0, (len(required) + len(preferred)) / 6)
confidence *= evidence
# Pull sparse-JD scores toward a neutral baseline rather than letting them float up.
final = neutral_baseline + (final - neutral_baseline) * (0.55 + 0.45 * evidence)
```

Surface it in the UI as *“Limited job description — score is low-confidence”*. Also stop treating an
empty `required_skills` list as `0.5`; treat it as “unknown” and redistribute that component's
weight across the components that do have evidence.

**Effort:** ~half a day, contained in `services/matching.py`. Add tests asserting a
one-line JD cannot exceed ~65.

---

## 2. Role mismatch is under-penalised — **P0** *(observed)*

**What happened.** *“Customer Experience Analyst”* scored **68.8 (MAYBE)** because the JD mentioned
ML/LLM/RAG in passing. Role alignment is only 15% of the blend, so strong skill overlap carries an
irrelevant role.

**Fix.** Make role a **gate**, not just a weight: when the posting's role family has no overlap with
the candidate's targets *and* title-token overlap is zero, cap the final score at ~55 and set the
recommendation no higher than `MAYBE`. This mirrors how the graduation-year rule already works.

**Effort:** ~2 hours in `check_eligibility`. Needs a test that a "Sales Manager" JD mentioning
Python cannot reach APPLY.

---

## 3. Experience-requirement parsing has false positives — **P0** *(observed)*

**What happened.** *“Python & React Engineer with AI”* was excluded with *“Requires 20+ years of
experience”*. Almost certainly a phrase like “20+ years of combined team experience” or “founded 20
years ago” — the regex does not check whose experience it is.

**Fix.**
- Reject matches where the number exceeds ~15 unless the sentence also contains a
  candidate-directed cue (`you`, `candidate`, `applicant`, `required`, `must have`).
- Prefer a match found inside a *Requirements* section over one anywhere in the body.
- When several candidates exist, take the **minimum** plausible value, not the first.

**Effort:** ~3 hours in `normalization.parse_experience_range`, plus parametrised tests using real
false-positive strings.

---

## 4. India coverage depends on manual board configuration — **P1**

The open aggregators skew remote/global. Real Indian coverage needs
`GREENHOUSE_BOARDS` / `LEVER_COMPANIES` / `ASHBY_ORGS` populated by hand, which most users won't do.

**Fix.**
1. Ship a curated `data/india_boards.yaml` of Indian tech companies with their board slugs, and a
   Settings screen to toggle them individually.
2. Add a **board discovery** helper: given a company name, probe the three public board APIs and
   report which one hosts it.
3. Add connectors for other permitted India-relevant sources (SmartRecruiters, Workable, Recruitee
   all publish public board APIs).

**Effort:** 1–2 days. Highest leverage item for actual usefulness in the Indian market.

---

## 5. Deterministic tailoring cannot reword — **P1**

Without an LLM, `tailor_resume` only reorders and trims; bullets keep their original wording. That
is safe but leaves ATS keyword coverage on the table.

**Fix.** A rule-based rewriter that stays provenance-clean:
- lead with a strong action verb from a curated list when a bullet starts weakly
- substitute JD vocabulary **only** for terms already in the bullet via a synonym map
  (`built ↔ engineered`, `made ↔ developed`) — never introducing a new noun
- enforce a target bullet length

Because it only permutes existing tokens, the guard passes by construction.

**Effort:** ~1 day in `services/tailoring.py`.

---

## 6. `best_match` is O(claims × statements) — **P1**

The provenance guard fuzzy-compares each claim against every profile statement. Fine at ~50
statements; slow for a long career. Same issue for match scoring, which loads all jobs into Python.

**Fix.** Pre-filter candidates by token-set overlap before running `rapidfuzz`; index statements by
their content tokens. For matching, push ANN retrieval into pgvector
(`ORDER BY embedding <=> :query LIMIT n`) instead of scoring everything.

**Effort:** ~1 day. Not urgent at single-user scale but the pgvector column is already there.

---

## 7. Test coverage gaps — **P1**

175 tests pass, but these paths are untested:

| Untested | Risk |
|---|---|
| LLM provider adapters (Anthropic/OpenAI/Gemini) | Response-shape changes break silently |
| Celery path of `enqueue()` | Only the inline path is exercised |
| Resume import (PDF/DOCX parsing) | No fixture files |
| Playwright E2E | Spec asks for it; not present |
| pgvector on real PostgreSQL | CI runs SQLite only |

**Fix.** Mock-transport tests for each provider; a `docker compose -f docker-compose.test.yml` job
running the suite against real PostgreSQL; small committed PDF/DOCX fixtures; three Playwright
flows (register → profile → discover; tailor → approve → export; drag a Kanban card).

**Effort:** 2–3 days.

---

## 8. Frontend gaps — **P1/P2**

- **Resume editing is read-only.** `PUT /resumes/versions/{id}` accepts an edited document and the
  UI calls it on approve-revocation, but there is no bullet-level editor. **P1**
- **Optimistic Kanban reordering** persists status but not intra-lane position (`board_position` is
  saved only via the explicit reorder endpoint, which the drag handler doesn't call). **P2**
- **No skeleton on the jobs list during filter changes** — it flashes empty. **P2**
- **`/preferences` is not in the sidebar** (reachable from Profile and Settings only). **P2**
- **No virtualisation** on long job lists. **P2**

---

## 9. Learning from outcomes is not implemented — **P1**

Spec §23 asks for recommendations that learn from tracked outcomes. Today analytics *reports*
correlations (`match_score_vs_response`, `skill_gaps`) but nothing feeds back into ranking.

**Fix.** Once ≥30 applications with outcomes exist, fit a simple logistic regression over
(match score, source, role family, remote type, salary disclosed) → responded, and use its
coefficient as a bounded ranking multiplier. Gate it behind `MIN_SAMPLE_SIZE * 4` and always show
the sample size. Deliberately simple and inspectable — no black box in the ranking path.

**Effort:** ~2 days.

---

## 10. Operational hardening — **P2**

- **No refresh-token revocation.** Logout is client-side only; a stolen refresh token stays valid
  for 30 days. Add a `revoked_tokens` table keyed by `jti`.
- **Rate limiting is per-process** without Redis — fine for one container, wrong behind a replica set.
- **No request-size limit** beyond the upload cap; add a body-size middleware.
- **Storage is local disk.** Exported resumes live in a Docker volume; S3 would be needed for
  multi-instance deployment.
- **No backups.** Document a `pg_dump` cron in `deployment.md`.
- **`.gitignore` is missing** (its creation was declined during the build) — add it before the first
  commit so `.env`, `*.db` and `node_modules/` are never committed.

---

## 11. Cost and latency — **P2**

- JD analysis caches on `(operation, model, system, user prompt)`. Two identical postings from
  different sources each pay for one LLM call; keying the cache on `description_hash` would
  deduplicate that.
- Matching calls the LLM per job. For a 200-job ingest with a provider configured this is 200 calls.
  Batch 10 jobs per request, or only run the LLM pass on the top 20 by deterministic score.

---

## Suggested order

| Sprint | Items | Outcome |
|---|---|---|
| 1 | 1, 2, 3 | Match scores you can trust |
| 2 | 4 | Genuinely useful Indian job coverage |
| 3 | 7, 10 | Confidence to run it continuously |
| 4 | 5, 8 | Better resumes, better editing |
| 5 | 6, 9, 11 | Scale, learning, cost |

Items 1–3 are the ones worth doing before relying on this for a real job hunt: they are the cases
where the system is currently **confidently wrong**, which is worse than being unhelpful.
