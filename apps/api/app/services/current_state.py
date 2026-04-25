import json

from sqlalchemy.orm import Session

from app.models.models import (
    Blocker,
    BreakthroughRequirement,
    Claim,
    CurrentStateReport,
    Node,
    ProvenanceRecord,
    RetrievedSourceCandidate,
    RetrievalSession,
    Source,
    SourceChunk,
    Equation,
    Workspace,
)
from app.services.discovery_engine import plausibility_report
from app.services.provenance import add_provenance


def generate_current_state_report(
    db: Session, workspace_id: int, target_node_id: int | None = None, options: dict | None = None
):
    ws = db.get(Workspace, workspace_id)
    if not ws:
        return None
    nodes = db.query(Node).filter(Node.workspace_id == workspace_id).all()
    claims = db.query(Claim).filter(Claim.workspace_id == workspace_id).all()
    blockers = (
        db.query(Blocker)
        .filter(Blocker.workspace_id == workspace_id)
        .order_by(Blocker.severity.desc())
        .all()
    )
    breakthroughs = db.query(BreakthroughRequirement).filter(BreakthroughRequirement.workspace_id == workspace_id).all()
    sessions = (
        db.query(RetrievalSession)
        .filter(RetrievalSession.workspace_id == workspace_id)
        .order_by(RetrievalSession.updated_at.desc())
        .all()
    )
    candidate_count = (
        db.query(RetrievedSourceCandidate)
        .filter(RetrievedSourceCandidate.workspace_id == workspace_id)
        .count()
    )
    source_count = db.query(Source).filter(Source.workspace_id == workspace_id).count()
    sources = db.query(Source).filter(Source.workspace_id == workspace_id).all()
    sources_by_id = {s.id: s for s in sources}
    accepted_candidates = (
        db.query(RetrievedSourceCandidate)
        .filter(RetrievedSourceCandidate.workspace_id == workspace_id, RetrievedSourceCandidate.status == "accepted")
        .count()
    )
    source_chunks = db.query(SourceChunk).filter(SourceChunk.workspace_id == workspace_id).all()
    chunks_by_id = {c.id: c for c in source_chunks}
    support = sorted([c for c in claims if c.claim_type in {"supported", "observation", "supports", "implies"}], key=lambda x: (x.evidence_strength, x.confidence), reverse=True)[:8]
    contradictions = sorted([c for c in claims if c.claim_type in {"contradicted", "constraint", "contradiction", "constrains"}], key=lambda x: (x.evidence_strength, x.confidence), reverse=True)[:8]
    constraints = sorted([c for c in claims if c.claim_type in {"constraint", "constrains"}], key=lambda x: (x.evidence_strength, x.confidence), reverse=True)[:10]
    observations = sorted([c for c in claims if c.claim_type in {"observation", "result"}], key=lambda x: (x.evidence_strength, x.confidence), reverse=True)[:10]
    equations = db.query(Equation).join(Node, Equation.node_id == Node.id).filter(Node.workspace_id == workspace_id).all()
    support_with_trace = []
    for c in support:
        chunk = chunks_by_id.get(c.source_chunk_id) if c.source_chunk_id else None
        support_with_trace.append(
            {
                "claim_id": c.id,
                "statement": c.statement,
                "confidence": c.confidence,
                "evidence_strength": c.evidence_strength,
                "source_chunk_id": c.source_chunk_id,
                "source_id": chunk.source_id if chunk else None,
                "acquisition_level": (
                    json.loads((sources_by_id.get(chunk.source_id).ingestion_metadata_json or "{}")).get("acquisition_level")
                    if chunk and sources_by_id.get(chunk.source_id)
                    else None
                ),
            }
        )
    contradictions_with_trace = []
    for c in contradictions:
        chunk = chunks_by_id.get(c.source_chunk_id) if c.source_chunk_id else None
        contradictions_with_trace.append(
            {
                "claim_id": c.id,
                "statement": c.statement,
                "confidence": c.confidence,
                "evidence_strength": c.evidence_strength,
                "source_chunk_id": c.source_chunk_id,
                "source_id": chunk.source_id if chunk else None,
                "acquisition_level": (
                    json.loads((sources_by_id.get(chunk.source_id).ingestion_metadata_json or "{}")).get("acquisition_level")
                    if chunk and sources_by_id.get(chunk.source_id)
                    else None
                ),
            }
        )
    branch_counts: dict[str, int] = {}
    for n in nodes:
        branch_counts[n.type] = branch_counts.get(n.type, 0) + 1
    ranked_branches = sorted(branch_counts.items(), key=lambda kv: kv[1], reverse=True)
    ppl = plausibility_report(db, workspace_id)
    open_questions = []
    if not support:
        open_questions.append("Evidence support remains sparse; run retrieval and extraction on primary branches.")
    if not blockers:
        open_questions.append("No blockers were persisted yet; run blocker analysis on root concept.")
    if candidate_count < 10:
        open_questions.append("Retrieval coverage is still thin; expand retrieval lanes into prerequisite domains.")
    next_actions = [
        {"action": "continue_gathering", "reason": "Raise source coverage across missing lanes."},
        {"action": "deepen_blocker_analysis", "reason": "Rank high-severity blockers and map prerequisites."},
        {"action": "generate_hypotheses", "reason": "Create testable candidate paths for top blockers."},
        {"action": "attempt_solution_paths", "reason": "Only after current-state map reaches sufficient coverage."},
    ]
    evidence_trace_paths = []
    for row in support_with_trace[:5]:
        if row["source_id"] and row["source_chunk_id"]:
            evidence_trace_paths.append(
                {
                    "claim_id": row["claim_id"],
                    "source_id": row["source_id"],
                    "source_chunk_id": row["source_chunk_id"],
                    "acquisition_level": row.get("acquisition_level"),
                    "path": f"retrieval_candidate -> source:{row['source_id']} -> chunk:{row['source_chunk_id']} -> claim:{row['claim_id']}",
                }
            )
    provenance_samples = (
        db.query(ProvenanceRecord)
        .filter(ProvenanceRecord.workspace_id == workspace_id)
        .order_by(ProvenanceRecord.timestamp.desc())
        .limit(20)
        .all()
    )
    report_body = {
        "phase": "map_reality",
        "concept": ws.title,
        "objective": ws.objective,
        "domain_map": [{"branch": b, "count": c} for b, c in ranked_branches[:15]],
        "evidence_map": {
            "supporting_claims": support_with_trace,
            "contradictions_constraints": contradictions_with_trace,
            "constraints": [{"claim_id": c.id, "statement": c.statement, "confidence": c.confidence} for c in constraints],
            "results_observations": [{"claim_id": c.id, "statement": c.statement, "confidence": c.confidence} for c in observations],
            "equation_signals": [{"equation_id": e.id, "plain_text": e.plain_text[:180]} for e in equations[:12]],
            "traceable_evidence_paths": evidence_trace_paths,
        },
        "blockers": [{"id": b.id, "title": b.title, "severity": b.severity} for b in blockers[:10]],
        "breakthroughs": [{"id": b.id, "title": b.title, "domain": b.domain} for b in breakthroughs[:12]],
        "retrieval_summary": [
            {
                "session_id": s.id,
                "status": s.status,
                "root_concept": s.root_concept,
                "coverage_summary": json.loads(s.coverage_summary_json or "{}"),
            }
            for s in sessions[:5]
        ],
        "current_plausibility": ppl,
        "open_questions": open_questions,
        "next_actions": next_actions,
        "trace": {
            "node_ids": [n.id for n in nodes[:50]],
            "claim_ids": [c.id for c in claims[:50]],
            "blocker_ids": [b.id for b in blockers[:30]],
            "breakthrough_ids": [b.id for b in breakthroughs[:30]],
            "retrieval_session_ids": [s.id for s in sessions[:20]],
            "source_count": source_count,
            "accepted_candidate_count": accepted_candidates,
            "source_depth_summary": [
                {
                    "source_id": s.id,
                    "title": s.title,
                    "acquisition_level": json.loads(s.ingestion_metadata_json or "{}").get("acquisition_level"),
                    "acquisition_status": json.loads(s.ingestion_metadata_json or "{}").get("acquisition_status"),
                    "content_length": json.loads(s.ingestion_metadata_json or "{}").get("content_length"),
                    "extraction_quality_hint": json.loads(s.ingestion_metadata_json or "{}").get("extraction_quality_hint"),
                }
                for s in sources[:20]
            ],
            "provenance_recent": [
                {
                    "id": p.id,
                    "entity_type": p.entity_type,
                    "entity_id": p.entity_id,
                    "source_id": p.source_id,
                    "source_chunk_id": p.source_chunk_id,
                    "extraction_stage": p.extraction_stage,
                    "extraction_method": p.extraction_method,
                }
                for p in provenance_samples
            ],
        },
    }
    report = CurrentStateReport(
        workspace_id=workspace_id,
        target_node_id=target_node_id,
        title=f"Current State: {ws.title}",
        summary=f"{len(support)} supporting claims, {len(contradictions)} constraints, {len(blockers)} blockers, {candidate_count} retrieved candidates.",
        report_json=json.dumps(report_body),
        overall_plausibility=ppl.get("overall", 0.0),
    )
    db.add(report)
    db.commit()
    db.refresh(report)
    add_provenance(
        db,
        workspace_id=workspace_id,
        entity_type="current_state_report",
        entity_id=report.id,
        source_ids=sorted({p["source_id"] for p in evidence_trace_paths if p.get("source_id")})[:20],
        extraction_stage="current_state_synthesis",
        extraction_method="generate_current_state_report",
        confidence=report.overall_plausibility,
        authored_mode="rule_extracted",
    )
    db.commit()
    return report
