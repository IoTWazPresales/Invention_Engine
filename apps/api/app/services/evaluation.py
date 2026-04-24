import json
from datetime import datetime

from sqlalchemy.orm import Session

from app.models.models import BenchmarkExpectation, Blocker, BreakthroughRequirement, Claim, EvaluationReport, Hypothesis, LinkProposal, Workspace


def _score_list(expected: list[str], observed: list[str]) -> float:
    if not expected:
        return 1.0
    hits = sum(1 for e in expected if any(e.lower() in o.lower() for o in observed))
    return round(hits / len(expected), 2)


def run_workspace_evaluation(db: Session, workspace_id: int):
    workspace = db.get(Workspace, workspace_id)
    if not workspace:
        return None

    exp_rows = db.query(BenchmarkExpectation).filter(BenchmarkExpectation.workspace_id == workspace_id).all()
    expected = {row.expectation_type: json.loads(row.expected_items_json) for row in exp_rows}

    observed = {
        "extracted_claims": [c.statement for c in db.query(Claim).filter(Claim.workspace_id == workspace_id).all()],
        "blockers": [b.title for b in db.query(Blocker).filter(Blocker.workspace_id == workspace_id).all()],
        "breakthroughs": [b.title for b in db.query(BreakthroughRequirement).filter(BreakthroughRequirement.workspace_id == workspace_id).all()],
        "contradictions": [c.statement for c in db.query(Claim).filter(Claim.workspace_id == workspace_id, Claim.claim_type == "contradicted").all()],
        "bridges": [p.rationale for p in db.query(LinkProposal).filter(LinkProposal.workspace_id == workspace_id).all()],
        "plausibility_direction": ["up" if len(db.query(Hypothesis).filter(Hypothesis.workspace_id == workspace_id).all()) > 0 else "flat"],
    }

    scores = {k: _score_list(expected.get(k, []), observed.get(k, [])) for k in expected.keys()}
    overall = round(sum(scores.values()) / max(1, len(scores)), 2)

    report = EvaluationReport(
        workspace_id=workspace_id,
        benchmark_name=workspace.title,
        metrics_json=json.dumps(scores),
        overall_score=overall,
        report_body_json=json.dumps({"expected": expected, "observed": observed}),
        created_at=datetime.utcnow(),
    )
    db.add(report)
    db.commit()
    db.refresh(report)
    return report
