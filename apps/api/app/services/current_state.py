import json

from sqlalchemy.orm import Session

from app.models.models import (
    Blocker,
    BreakthroughRequirement,
    Claim,
    CurrentStateReport,
    Node,
    RetrievedSourceCandidate,
    RetrievalSession,
    Workspace,
)
from app.services.discovery_engine import plausibility_report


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
    support = sorted([c for c in claims if c.claim_type in {"supported", "observation"}], key=lambda x: (x.evidence_strength, x.confidence), reverse=True)[:8]
    contradictions = sorted([c for c in claims if c.claim_type in {"contradicted", "constraint", "contradiction"}], key=lambda x: (x.evidence_strength, x.confidence), reverse=True)[:8]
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
    report_body = {
        "phase": "map_reality",
        "concept": ws.title,
        "objective": ws.objective,
        "domain_map": [{"branch": b, "count": c} for b, c in ranked_branches[:15]],
        "evidence_map": {
            "supporting_claims": [
                {"claim_id": c.id, "statement": c.statement, "confidence": c.confidence, "evidence_strength": c.evidence_strength}
                for c in support
            ],
            "contradictions_constraints": [
                {"claim_id": c.id, "statement": c.statement, "confidence": c.confidence, "evidence_strength": c.evidence_strength}
                for c in contradictions
            ],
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
    return report
