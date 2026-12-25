"""Job discovery graph.

``discover -> deduplicate -> analyze_jd -> match_candidate -> rank -> human review``

Only ``analyze_jd`` and ``match_candidate`` can involve an LLM; the rest is
deterministic code, per the project's "prefer deterministic software" principle.
The graph exists to make the pipeline observable and restartable, not to add
reasoning where none is needed.

The graph deliberately *ends* at human review: jobs are surfaced to the user,
and nothing downstream (tailoring, applying) happens without an explicit action.
"""

from __future__ import annotations

import uuid
from typing import Any

from langgraph.graph import END, START, StateGraph
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agents.state import DiscoveryState
from app.core.logging import get_logger
from app.db.session import session_scope
from app.models.job import Job, JobMatch
from app.models.profile import CandidateProfile
from app.services.dedup import deduplicate_job
from app.services.ingestion import (
    build_locations,
    build_queries,
    embed_job,
    ingest_from_source,
    sync_source_registry,
)
from app.services.jd_analysis import analyze_job
from app.services.matching import build_candidate_snapshot, compute_rank_score, upsert_match
from app.services.observability import agent_run
from app.sources.registry import enabled_sources, get_source

log = get_logger(__name__)

AGENT_NAME = "job_discovery"


def _load_profile(session: Session, user_id: uuid.UUID | None) -> tuple[Any, Any]:
    """Return ``(profile, snapshot)``; both None when there is no profile."""
    if user_id is None:
        return None, None
    profile = session.execute(
        select(CandidateProfile).where(CandidateProfile.user_id == user_id)
    ).scalar_one_or_none()
    if profile is None:
        return None, None
    return profile, build_candidate_snapshot(profile)


# --------------------------------------------------------------------- nodes
def node_discover(state: DiscoveryState) -> DiscoveryState:
    """Fetch and persist postings from every enabled connector."""
    user_id = state.get("user_id")
    job_ids: list[uuid.UUID] = []
    errors: list[str] = list(state.get("errors", []))
    stats = {"fetched": 0, "created": 0, "updated": 0}

    with (
        session_scope() as session,
        agent_run(
            session,
            AGENT_NAME,
            node="discover",
            user_id=user_id,
            trace_id=state.get("trace_id", ""),
            input_payload={
                "sources": state.get("source_slugs", []),
                "queries": state.get("queries", []),
            },
        ) as run,
    ):
        sync_source_registry(session)
        profile, _ = _load_profile(session, user_id)

        queries = state.get("queries") or build_queries(profile)
        locations = state.get("locations") or build_locations(profile)
        disabled = (
            list(profile.preference.disabled_sources)
            if profile is not None and profile.preference is not None
            else []
        )

        slugs = state.get("source_slugs") or []
        connectors = (
            [c for slug in slugs if (c := get_source(slug)) is not None and c.is_configured]
            if slugs
            else enabled_sources(disabled)
        )
        limit = state.get("max_per_source") or 100

        for connector in connectors:
            source_stats, jobs = ingest_from_source(
                session, connector, queries, locations, max_jobs=limit
            )
            stats["fetched"] += source_stats.fetched
            stats["created"] += source_stats.created
            stats["updated"] += source_stats.updated
            errors.extend(source_stats.errors)
            job_ids.extend(job.id for job in jobs)
            session.commit()

        run.output_payload = {"jobs": len(job_ids), **stats}

    return {**state, "job_ids": job_ids, "stats": stats, "errors": errors}


def node_deduplicate(state: DiscoveryState) -> DiscoveryState:
    """Link cross-source duplicates and demote non-canonical postings."""
    job_ids = state.get("job_ids", [])
    duplicates = 0

    if job_ids:
        with (
            session_scope() as session,
            agent_run(
                session,
                AGENT_NAME,
                node="deduplicate",
                user_id=state.get("user_id"),
                trace_id=state.get("trace_id", ""),
                input_payload={"jobs": len(job_ids)},
            ) as run,
        ):
            for job_id in job_ids:
                job = session.get(Job, job_id)
                if job is None:
                    continue
                try:
                    if deduplicate_job(session, job) is not None:
                        duplicates += 1
                except Exception as exc:  # noqa: BLE001
                    log.warning("dedup_node_failed", job_id=str(job_id), error=str(exc))
            run.output_payload = {"duplicate_groups": duplicates}

    return {**state, "stats": {**state.get("stats", {}), "duplicates": duplicates}}


def node_analyze(state: DiscoveryState) -> DiscoveryState:
    """Generate embeddings and run (cached) JD analysis."""
    job_ids = state.get("job_ids", [])
    analyzed = 0

    if job_ids:
        with (
            session_scope() as session,
            agent_run(
                session,
                AGENT_NAME,
                node="analyze_jd",
                user_id=state.get("user_id"),
                trace_id=state.get("trace_id", ""),
                input_payload={"jobs": len(job_ids)},
            ) as run,
        ):
            for job_id in job_ids:
                job = session.get(Job, job_id)
                if job is None or not job.is_active:
                    continue
                try:
                    embed_job(job)
                    analyze_job(
                        session,
                        job,
                        user_id=state.get("user_id"),
                        use_llm=state.get("use_llm", True),
                    )
                    analyzed += 1
                except Exception as exc:  # noqa: BLE001
                    log.warning("analyze_node_failed", job_id=str(job_id), error=str(exc))
            run.output_payload = {"analyzed": analyzed}

    return {**state, "stats": {**state.get("stats", {}), "analyzed": analyzed}}


def node_match(state: DiscoveryState) -> DiscoveryState:
    """Score every ingested job for the candidate."""
    job_ids = state.get("job_ids", [])
    user_id = state.get("user_id")
    matched = 0

    if job_ids and user_id is not None and state.get("score_matches", True):
        with (
            session_scope() as session,
            agent_run(
                session,
                AGENT_NAME,
                node="match_candidate",
                user_id=user_id,
                trace_id=state.get("trace_id", ""),
                input_payload={"jobs": len(job_ids)},
            ) as run,
        ):
            _, snapshot = _load_profile(session, user_id)
            if snapshot is not None:
                for job_id in job_ids:
                    job = session.get(Job, job_id)
                    if job is None or not job.is_active:
                        continue
                    try:
                        analysis = analyze_job(session, job, user_id=user_id, use_llm=False)
                        upsert_match(
                            session,
                            snapshot,
                            job,
                            analysis,
                            use_llm=state.get("use_llm", True),
                        )
                        matched += 1
                    except Exception as exc:  # noqa: BLE001
                        log.warning("match_node_failed", job_id=str(job_id), error=str(exc))
            run.output_payload = {"matched": matched}

    return {**state, "stats": {**state.get("stats", {}), "matched": matched}}


def node_rank(state: DiscoveryState) -> DiscoveryState:
    """Recompute ranking scores so 'best jobs today' ordering stays fresh."""
    user_id = state.get("user_id")
    ranked = 0

    if user_id is not None:
        with (
            session_scope() as session,
            agent_run(
                session,
                AGENT_NAME,
                node="rank",
                user_id=user_id,
                trace_id=state.get("trace_id", ""),
            ) as run,
        ):
            rows = session.execute(
                select(JobMatch, Job)
                .join(Job, Job.id == JobMatch.job_id)
                .where(JobMatch.user_id == user_id, Job.is_active.is_(True))
            ).all()
            for match, job in rows:
                match.rank_score = compute_rank_score(match, job)
                ranked += 1
            run.output_payload = {"ranked": ranked}

    return {
        **state,
        "stats": {**state.get("stats", {}), "ranked": ranked},
        "awaiting_review": True,
    }


# --------------------------------------------------------------------- graph
def build_discovery_graph():
    """Compile the discovery graph."""
    graph = StateGraph(DiscoveryState)
    graph.add_node("discover", node_discover)
    graph.add_node("deduplicate", node_deduplicate)
    graph.add_node("analyze_jd", node_analyze)
    graph.add_node("match_candidate", node_match)
    graph.add_node("rank", node_rank)

    graph.add_edge(START, "discover")
    graph.add_edge("discover", "deduplicate")
    graph.add_edge("deduplicate", "analyze_jd")
    graph.add_edge("analyze_jd", "match_candidate")
    graph.add_edge("match_candidate", "rank")
    # Ends here on purpose: the next step is a human choosing what to pursue.
    graph.add_edge("rank", END)
    return graph.compile()


_compiled = None


def get_discovery_graph():
    global _compiled  # noqa: PLW0603
    if _compiled is None:
        _compiled = build_discovery_graph()
    return _compiled


def run_discovery_graph(
    user_id: uuid.UUID | None,
    *,
    source_slugs: list[str] | None = None,
    queries: list[str] | None = None,
    locations: list[str] | None = None,
    max_per_source: int | None = None,
    score_matches: bool = True,
    use_llm: bool = True,
) -> DiscoveryState:
    """Execute the discovery pipeline end to end."""
    initial: DiscoveryState = {
        "user_id": user_id,
        "trace_id": uuid.uuid4().hex,
        "source_slugs": source_slugs or [],
        "queries": queries or [],
        "locations": locations or [],
        "max_per_source": max_per_source,
        "score_matches": score_matches,
        "use_llm": use_llm,
        "job_ids": [],
        "stats": {},
        "errors": [],
        "awaiting_review": False,
    }
    result = get_discovery_graph().invoke(initial)
    log.info("discovery_graph_complete", trace_id=initial["trace_id"], stats=result.get("stats"))
    return result
