"""Job deduplication.

The same posting routinely appears on an aggregator *and* the company's own
Greenhouse/Lever board. We keep one canonical job (preferring the first-party
board) and record the rest in a :class:`JobDuplicateGroup` so the UI can show
"Found on 3 sources" instead of three near-identical cards.

Signals, in decreasing confidence:

1. identical canonical URL
2. identical normalised description hash
3. same normalised company + high title similarity (+ compatible location)
4. fuzzy company/title similarity plus description token overlap
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field

from rapidfuzz import fuzz
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.core.logging import get_logger
from app.models.job import Job, JobDuplicateGroup
from app.services.text import jaccard, token_set

log = get_logger(__name__)

#: Sources whose postings are first-party and therefore preferred as canonical.
FIRST_PARTY_SOURCES = ("greenhouse", "lever", "ashby")

TITLE_SIMILARITY_THRESHOLD = 88.0
COMPANY_SIMILARITY_THRESHOLD = 90.0
DESCRIPTION_OVERLAP_THRESHOLD = 0.55
MATCH_CONFIDENCE_THRESHOLD = 0.75


@dataclass
class DuplicateVerdict:
    is_duplicate: bool
    confidence: float
    reasons: list[str] = field(default_factory=list)

    @property
    def reason(self) -> str:
        return "; ".join(self.reasons)


def compare_jobs(left: Job, right: Job) -> DuplicateVerdict:
    """Decide whether two jobs are the same posting."""
    reasons: list[str] = []

    if left.id == right.id:
        return DuplicateVerdict(False, 0.0)

    # 1. Exact canonical URL — the strongest possible signal.
    if left.canonical_url and left.canonical_url == right.canonical_url:
        return DuplicateVerdict(True, 1.0, ["identical canonical URL"])

    # 2. Same external id on the same source (should be prevented by the unique
    #    constraint, but re-ingestion races can produce it).
    if left.source == right.source and left.external_id == right.external_id:
        return DuplicateVerdict(True, 1.0, ["same source and external id"])

    # 3. Identical description content.
    if (
        left.description_hash
        and left.description_hash == right.description_hash
        and len(left.description) > 200
    ):
        return DuplicateVerdict(True, 0.97, ["identical job description"])

    # 4. Company + title similarity.
    if not left.company_normalized or not right.company_normalized:
        return DuplicateVerdict(False, 0.0)

    company_similarity = fuzz.token_sort_ratio(left.company_normalized, right.company_normalized)
    if company_similarity < COMPANY_SIMILARITY_THRESHOLD:
        return DuplicateVerdict(False, 0.0)

    title_similarity = fuzz.token_sort_ratio(left.title_normalized, right.title_normalized)
    if title_similarity < TITLE_SIMILARITY_THRESHOLD:
        return DuplicateVerdict(False, 0.0)

    reasons.append(f"company similarity {company_similarity:.0f}%")
    reasons.append(f"title similarity {title_similarity:.0f}%")
    confidence = 0.55 + 0.2 * (title_similarity / 100) + 0.1 * (company_similarity / 100)

    # Different cities usually mean genuinely different requisitions.
    left_location = left.location_normalized
    right_location = right.location_normalized
    if left_location and right_location:
        if left_location == right_location:
            confidence += 0.10
            reasons.append("same location")
        else:
            # Two cities usually means two genuinely separate requisitions, even
            # when the posting text is copied verbatim between them.
            confidence -= 0.35
            reasons.append(f"different locations ({left_location} vs {right_location})")

    overlap = jaccard(token_set(left.description[:4000]), token_set(right.description[:4000]))
    if overlap >= DESCRIPTION_OVERLAP_THRESHOLD:
        confidence += 0.15
        reasons.append(f"description overlap {overlap:.0%}")
    elif left.description and right.description and overlap < 0.2:
        confidence -= 0.20
        reasons.append(f"low description overlap {overlap:.0%}")

    confidence = max(0.0, min(1.0, confidence))
    return DuplicateVerdict(confidence >= MATCH_CONFIDENCE_THRESHOLD, confidence, reasons)


def find_duplicate_candidates(session: Session, job: Job, *, limit: int = 40) -> list[Job]:
    """Cheap candidate retrieval before the expensive pairwise comparison."""
    conditions = []
    if job.canonical_url:
        conditions.append(Job.canonical_url == job.canonical_url)
    if job.description_hash:
        conditions.append(Job.description_hash == job.description_hash)
    if job.company_normalized:
        conditions.append(Job.company_normalized == job.company_normalized)

    if not conditions:
        return []

    statement = (
        select(Job).where(Job.id != job.id, Job.is_active.is_(True), or_(*conditions)).limit(limit)
    )
    return list(session.execute(statement).scalars())


def _canonical_preference(job: Job) -> tuple[int, int, str]:
    """Sort key: first-party board wins, then longer description, then older row."""
    first_party = 0 if job.source in FIRST_PARTY_SOURCES else 1
    return (first_party, -len(job.description or ""), str(job.created_at))


def deduplicate_job(session: Session, job: Job) -> JobDuplicateGroup | None:
    """Link ``job`` into a duplicate group if it matches an existing posting.

    Returns the group when one was created or extended.
    """
    candidates = find_duplicate_candidates(session, job)
    if not candidates:
        return None

    matches: list[tuple[Job, DuplicateVerdict]] = []
    for candidate in candidates:
        verdict = compare_jobs(job, candidate)
        if verdict.is_duplicate:
            matches.append((candidate, verdict))

    if not matches:
        return None

    members = [job, *(m for m, _ in matches)]
    canonical = sorted(members, key=_canonical_preference)[0]
    duplicates = [m for m in members if m.id != canonical.id]
    confidence = min(v.confidence for _, v in matches)
    reason = "; ".join(dict.fromkeys(r for _, v in matches for r in v.reasons))

    group = session.execute(
        select(JobDuplicateGroup).where(JobDuplicateGroup.canonical_job_id == canonical.id)
    ).scalar_one_or_none()

    duplicate_ids = sorted({str(d.id) for d in duplicates})
    sources = sorted({canonical.source, *(d.source for d in duplicates)})

    if group is None:
        group = JobDuplicateGroup(
            canonical_job_id=canonical.id,
            duplicate_job_ids=duplicate_ids,
            confidence=round(confidence, 3),
            reason=reason[:1000],
            sources=sources,
        )
        session.add(group)
    else:
        merged = sorted(set(group.duplicate_job_ids) | set(duplicate_ids))
        group.duplicate_job_ids = merged
        group.sources = sorted(set(group.sources) | set(sources))
        group.confidence = round(min(group.confidence or 1.0, confidence), 3)
        group.reason = reason[:1000]

    # Non-canonical members are hidden from listings but kept for provenance.
    for duplicate in duplicates:
        duplicate.duplicate_of_id = canonical.id
        duplicate.is_active = False
    canonical.duplicate_of_id = None
    canonical.is_active = True

    log.info(
        "job_duplicates_linked",
        canonical=str(canonical.id),
        duplicates=len(duplicate_ids),
        confidence=round(confidence, 3),
    )
    return group


def duplicate_info_map(
    session: Session, job_ids: list[uuid.UUID]
) -> dict[uuid.UUID, JobDuplicateGroup]:
    """Batch-load duplicate groups for a page of jobs."""
    if not job_ids:
        return {}
    groups = session.execute(
        select(JobDuplicateGroup).where(JobDuplicateGroup.canonical_job_id.in_(job_ids))
    ).scalars()
    return {group.canonical_job_id: group for group in groups}
