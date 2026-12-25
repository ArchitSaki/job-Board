# Resume safety

The rule: **the system may reorder and reword your content, but it may never invent anything.**

Prompting is not a control. Models drift, get jailbroken, or simply pattern-match their way into a
plausible-sounding metric. So the enforcement lives in code that runs *after* generation, on every
path, whether or not an LLM was involved.

Implementation: [`app/services/provenance.py`](../apps/api/app/services/provenance.py).
Tests: [`tests/test_resume_safety.py`](../apps/api/tests/test_resume_safety.py).

---

## Where the guard sits

```
build master document (copied verbatim from the profile)
        ↓
deterministic re-ranking for the target job
        ↓
optional LLM rewrite  ← the only step that can introduce new text
        ↓
╔══════════════════════════════════════════════╗
║  PROVENANCE GUARD — runs unconditionally     ║
║  drops anything untraceable, records why     ║
╚══════════════════════════════════════════════╝
        ↓
persist as DRAFT  →  human approval  →  export unlocked
```

The guard runs even when `LLM_PROVIDER=heuristic`, so the invariant does not depend on which code
path produced the draft. The LangGraph resume pipeline additionally re-runs it as its own node.

---

## The verified corpus

`build_corpus(profile)` collects every statement the candidate has confirmed:

| Source | Contributes |
|---|---|
| Experience | title+company header, each responsibility, each achievement, technology list |
| Projects | name+description, architecture, responsibilities, outcomes, technology list |
| Education | degree, branch, college, university, graduation year |
| Certifications | name + issuer |
| Achievements | title + description |
| Skills | each **verified** skill (`is_verified=True` only) |
| Profile | summary, headline |

It also derives:

- `skills` — the canonical skill set the candidate may be credited with
- `vocabulary` — every normalised token appearing anywhere in the profile
- `profile_text` — the whole corpus, used to ground the summary line

A skill marked `is_verified=False` (something you are learning) is deliberately excluded, so it can
never reach a resume.

---

## The five checks

A claim is kept only if it passes **all** of them.

### 1. Skill containment
Every technology named in the claim must be in the candidate's verified skills, or present in the
source statement the claim was derived from.

> ✗ *“Deployed workloads on AWS using Kubernetes”* when neither is in the profile
> → *“Claims technologies not present in your profile: AWS, Kubernetes”*

### 2. Credential containment
Qualification words (`phd`, `mtech`, `bachelor`, `certified`, `licensed`, …) must already appear in
the profile. Checked case-insensitively — claiming a degree is too damaging to rely on
capitalisation.

> ✗ *“PhD in Computer Science”* for a B.E. candidate

### 3. Entity containment
Capitalised tokens (companies, universities, products) must appear in the profile vocabulary.
Sentence-initial words are skipped, and a list of ordinary capitalised English words
(`Built`, `Designed`, `Led`, …) is excluded so normal rewording is not blocked.

> ✗ *“Led the platform team at Google”* → *“Mentions organisations not in your profile: google”*

Tailoring passes the **target job's** title and company as `context_terms`, so a summary may say
*“Applying for AI Engineer at Acme”* without that being treated as a fabricated employer.

### 4. Metric containment
Every number in the claim must appear in the source statement. Invented metrics are the single most
damaging kind of resume fabrication.

> ✓ *“Built a RAG pipeline using Python and FastAPI”* (rewording — allowed)
> ✗ *“…reducing latency by 47%”* when 47 appears nowhere in your profile

Trivial numbers (1–5, 7, 24) are ignored so “24/7” or a list count does not trip the check.

### 5. Lexical grounding
The claim must be similar enough (`rapidfuzz`, ≥55%; ≥25% for summaries) to a *specific* source
statement to be plausibly a rewrite of it rather than a new assertion.

---

## What happens to a rejected claim

It is removed from the document and appended to `resume_versions.rejected_claims`:

```json
{
  "text": "Deployed production workloads on AWS using Kubernetes",
  "reason": "Claims technologies not present in your profile: AWS, Kubernetes",
  "section": "experience:Acme Labs",
  "closest_source": "Built a retrieval augmented generation pipeline using Python…",
  "similarity": 31.2
}
```

The resume detail page renders these struck through with the reason, so you can see exactly what the
AI tried to add — and decide whether to add the missing skill to your profile (if it is true) or
leave it out.

Accepted claims are stored in `resume_versions.provenance` with their `source_type`, `source_id` and
similarity, and shown under the **Provenance** tab.

---

## Deliberate design choices

**Strictness over recall.** A dropped-but-true bullet costs you one line. A kept-but-false bullet
costs you an interview and your credibility. The thresholds are tuned accordingly.

**The skills section is whitelist-only.** It may contain nothing outside `corpus.skills` — no fuzzy
matching, no “related skill” credit.

**Related skills never become claims.** The matching engine gives partial *score* credit for a
related skill (TypeScript for JavaScript), but that credit never reaches the resume. Scoring and
claiming are separate concerns.

**The LLM's own “strengths” are filtered too.** In `matching._llm_pass`, any strength the model
writes that credits an unlisted skill is discarded before it is shown.

---

## Tested guarantees

From `tests/test_resume_safety.py` (16 tests):

| Guarantee | Test |
|---|---|
| JD requiring AWS never yields an AWS claim | `test_system_must_not_claim_aws_when_jd_requires_it` |
| An LLM-invented skill is rejected and recorded | `test_llm_invented_skill_is_rejected` |
| Legitimate rewording is preserved | `test_reworded_bullet_keeping_same_facts_is_verified` |
| Invented metrics rejected | `test_invented_metric_is_rejected` |
| Invented employers rejected | `test_invented_employer_is_rejected` |
| Invented degrees rejected | `test_invented_degree_is_rejected` |
| Unverified skills excluded from the corpus | `test_unverified_skill_is_excluded_from_corpus` |
| Tailored bullets are a **subset** of the master's | `test_tailoring_reorders_but_does_not_add` |
| Every surviving bullet carries provenance | `test_every_surviving_bullet_carries_provenance` |
| Common fabrications rejected (parametrised) | `test_common_fabrications_are_rejected` |

---

## Known limits

- **Semantic paraphrase is not detected.** A claim that keeps every token but inverts the meaning
  (“failed to deliver X” → “delivered X”) would pass lexical grounding. Mitigated in practice
  because the LLM is asked to reword, not to negate — but it is not *proven* safe.
- **The corpus is only as honest as the profile.** The guard verifies claims against what you
  entered; it cannot verify that what you entered is true.
- **Entity checking is capitalisation-based** and so weaker on all-lowercase text.
