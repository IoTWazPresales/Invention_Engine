import json
from dataclasses import dataclass

from sqlalchemy.orm import Session

from app.models.models import (
    CoverageGap,
    RetrievalQuery,
    RetrievalSession,
    RetrievedSourceCandidate,
    SearchExpansionDecision,
    Workspace,
)
from app.services.provenance import add_provenance


LANES = [
    "direct_concept",
    "fundamentals_background",
    "blockers_constraints",
    "contradictions",
    "prerequisite_domains",
    "theory_mechanisms",
    "equations_models",
    "experiments_simulations",
    "engineering_implementation",
    "analogous_systems",
]


@dataclass
class RetrievalRunResult:
    session_id: int
    candidates_created: int
    gaps_identified: int
    expansions_created: int
    status: str


def build_retrieval_plan(db: Session, workspace_id: int, root_concept: str | None, objective: str | None):
    ws = db.get(Workspace, workspace_id)
    if not ws:
        return None
    concept = (root_concept or ws.title or "Unknown concept").strip()
    objective_text = (objective or ws.objective or ws.root_question or "").strip()
    plan = {
        "root_concept": concept,
        "objective": objective_text,
        "lanes": LANES,
        "queries": [
            {"lane": "direct_concept", "query": f"{concept} overview"},
            {"lane": "fundamentals_background", "query": f"{concept} fundamentals theory equations"},
            {"lane": "blockers_constraints", "query": f"{concept} bottlenecks constraints limitations"},
            {"lane": "prerequisite_domains", "query": f"{concept} enabling technologies prerequisite breakthroughs"},
            {"lane": "analogous_systems", "query": f"{concept} analogies adjacent domains"},
        ],
        "coverage_thresholds": {
            "min_candidates_per_lane": 2,
            "max_duplication_overlap": 0.6,
            "stop_marginal_value_below": 0.25,
        },
    }
    session = RetrievalSession(
        workspace_id=workspace_id,
        root_concept=concept,
        objective=objective_text,
        status="planned",
        plan_json=json.dumps(plan),
        coverage_summary_json=json.dumps({"lanes_total": len(LANES), "covered": 0}),
        marginal_value_score=1.0,
    )
    db.add(session)
    db.flush()
    for idx, q in enumerate(plan["queries"], start=1):
        db.add(
            RetrievalQuery(
                retrieval_session_id=session.id,
                workspace_id=workspace_id,
                lane=q["lane"],
                query_text=q["query"],
                priority=idx,
                status="planned",
                rationale=f"Lane {q['lane']} seed query",
            )
        )
    db.commit()
    db.refresh(session)
    add_provenance(
        db,
        workspace_id,
        "retrieval_session",
        session.id,
        extraction_stage="retrieval_plan",
        extraction_method="deterministic_retrieval_planner",
        confidence=0.65,
        authored_mode="rule_extracted",
    )
    db.commit()
    return session


def _score_candidate(title: str, lane: str, rank: int):
    relevance = max(0.2, 0.9 - rank * 0.12)
    credibility = 0.8 if lane in {"fundamentals_background", "theory_mechanisms"} else 0.62
    evidence_density = 0.72 if "equation" in title.lower() or "experiment" in title.lower() else 0.55
    novelty = 0.44 + (rank * 0.06)
    duplication = min(0.7, 0.15 + rank * 0.1)
    coverage = 0.7 if lane in {"prerequisite_domains", "analogous_systems"} else 0.55
    foundational = 0.76 if lane in {"direct_concept", "fundamentals_background"} else 0.52
    recency = 0.6
    aggregate = (
        relevance * 0.24
        + credibility * 0.2
        + evidence_density * 0.14
        + novelty * 0.1
        + (1 - duplication) * 0.12
        + coverage * 0.1
        + foundational * 0.06
        + recency * 0.04
    )
    return {
        "relevance_score": round(relevance, 3),
        "credibility_score": round(credibility, 3),
        "evidence_density_score": round(evidence_density, 3),
        "novelty_score": round(novelty, 3),
        "duplication_overlap_score": round(duplication, 3),
        "domain_coverage_score": round(coverage, 3),
        "foundational_value_score": round(foundational, 3),
        "recency_score": round(recency, 3),
        "aggregate_score": round(aggregate, 3),
    }


def run_retrieval(db: Session, workspace_id: int, session_id: int, max_candidates_per_query: int = 3):
    session = db.get(RetrievalSession, session_id)
    if not session or session.workspace_id != workspace_id:
        return None
    queries = (
        db.query(RetrievalQuery)
        .filter(RetrievalQuery.retrieval_session_id == session_id)
        .order_by(RetrievalQuery.priority.asc())
        .all()
    )
    concept = session.root_concept
    created = 0
    covered_lanes: set[str] = set()
    for q in queries:
        q.status = "executed"
        for rank in range(max_candidates_per_query):
            title = f"{concept}: {q.lane.replace('_', ' ')} reference {rank + 1}"
            scores = _score_candidate(title, q.lane, rank)
            candidate = RetrievedSourceCandidate(
                retrieval_session_id=session_id,
                retrieval_query_id=q.id,
                workspace_id=workspace_id,
                title=title,
                url=f"https://example.org/{concept.lower().replace(' ', '-')}/{q.lane}/{rank+1}",
                source_class="general_web",
                snippet=f"Candidate retrieved for lane {q.lane}",
                status="candidate",
                metadata_json=json.dumps({"lane": q.lane, "rank": rank + 1}),
                **scores,
            )
            db.add(candidate)
            db.flush()
            add_provenance(
                db,
                workspace_id,
                "retrieved_source_candidate",
                candidate.id,
                extraction_stage="retrieval_run",
                extraction_method="deterministic_retrieval_runner",
                confidence=candidate.aggregate_score,
                authored_mode="rule_extracted",
            )
            created += 1
            covered_lanes.add(q.lane)
    # simple coverage-gap detection
    missing_lanes = [lane for lane in LANES if lane not in covered_lanes]
    gaps_created = 0
    for lane in missing_lanes[:3]:
        db.add(
            CoverageGap(
                retrieval_session_id=session.id,
                workspace_id=workspace_id,
                domain=lane,
                reason=f"No candidates retrieved for lane {lane}",
                severity=0.7,
                status="open",
            )
        )
        gaps_created += 1
    session.status = "completed"
    session.coverage_summary_json = json.dumps(
        {
            "lanes_total": len(LANES),
            "covered": len(covered_lanes),
            "missing": len(missing_lanes),
            "candidates": created,
        }
    )
    session.marginal_value_score = max(0.15, 1 - (created / 80.0))
    db.commit()
    return RetrievalRunResult(
        session_id=session.id,
        candidates_created=created,
        gaps_identified=gaps_created,
        expansions_created=0,
        status=session.status,
    )


def expand_retrieval(db: Session, workspace_id: int, session_id: int, domains: list[str], rationale: str):
    session = db.get(RetrievalSession, session_id)
    if not session or session.workspace_id != workspace_id:
        return None
    additions = []
    for domain in domains:
        query_text = f"{session.root_concept} {domain} prerequisite mechanism"
        q = RetrievalQuery(
            retrieval_session_id=session_id,
            workspace_id=workspace_id,
            lane="prerequisite_domains",
            query_text=query_text,
            priority=50,
            status="planned",
            rationale=f"Expansion for domain gap {domain}",
        )
        db.add(q)
        db.flush()
        additions.append(query_text)
    decision = SearchExpansionDecision(
        retrieval_session_id=session_id,
        workspace_id=workspace_id,
        decision="expand",
        rationale=rationale,
        new_queries_json=json.dumps(additions),
    )
    db.add(decision)
    db.commit()
    return decision
