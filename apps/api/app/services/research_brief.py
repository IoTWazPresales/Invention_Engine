import json
from datetime import datetime

from sqlalchemy.orm import Session

from app.models.models import (
    Blocker,
    BreakthroughRequirement,
    Claim,
    ChunkDomainTag,
    Experiment,
    Hypothesis,
    LinkProposal,
    MergeProposal,
    Node,
    ProvenanceRecord,
    ResearchBrief,
    Source,
    SourceChunk,
    Workspace,
)
from app.services.discovery_engine import analysis_program, bridges, plausibility_report


def _evidence_richness_score(prov_count: int, confidence: float) -> float:
    return round(confidence * 0.7 + min(1.0, prov_count / 5) * 0.3, 3)


def collect_relevant_graph_state(db: Session, workspace_id: int, target_node_id: int | None = None):
    claims = db.query(Claim).filter(Claim.workspace_id == workspace_id).all()
    blockers = db.query(Blocker).filter(Blocker.workspace_id == workspace_id).all()
    breakthroughs = db.query(BreakthroughRequirement).filter(BreakthroughRequirement.workspace_id == workspace_id).all()
    hypotheses = db.query(Hypothesis).filter(Hypothesis.workspace_id == workspace_id).all()
    experiments = db.query(Experiment).filter(Experiment.workspace_id == workspace_id).all()
    links = db.query(LinkProposal).filter(LinkProposal.workspace_id == workspace_id).all()
    merges = db.query(MergeProposal).filter(MergeProposal.workspace_id == workspace_id).all()
    chunks = db.query(SourceChunk).filter(SourceChunk.workspace_id == workspace_id).all()
    sources = db.query(Source).filter(Source.workspace_id == workspace_id).all()
    domain_tags = db.query(ChunkDomainTag).filter(ChunkDomainTag.workspace_id == workspace_id).all()
    provenances = db.query(ProvenanceRecord).filter(ProvenanceRecord.workspace_id == workspace_id).all()

    if target_node_id:
        claims = [c for c in claims if c.node_id == target_node_id or c.node_id is None]

    return {
        "claims": claims,
        "blockers": blockers,
        "breakthroughs": breakthroughs,
        "hypotheses": hypotheses,
        "experiments": experiments,
        "links": links,
        "merges": merges,
        "chunks": chunks,
        "sources": sources,
        "domain_tags": domain_tags,
        "provenances": provenances,
    }


def rank_supporting_evidence(state: dict):
    claims = [c for c in state["claims"] if c.claim_type in ["supported", "supports", "implies"]]
    prov_by_claim = {
        c.id: [p for p in state["provenances"] if p.entity_type == "claim" and p.entity_id == c.id]
        for c in claims
    }
    scored = []
    for c in claims:
        prov = prov_by_claim.get(c.id, [])
        score = _evidence_richness_score(len(prov), float(c.confidence) * float(c.evidence_strength))
        scored.append((score, c, prov))
    scored.sort(key=lambda x: x[0], reverse=True)
    return scored[:8]


def rank_contradictions(state: dict):
    claims = [c for c in state["claims"] if c.claim_type in ["contradicted", "contradicts", "constrains"]]
    scored = sorted(claims, key=lambda c: (c.evidence_strength * c.confidence), reverse=True)
    return scored[:8]


def summarize_blockers(state: dict):
    blockers = sorted(state["blockers"], key=lambda b: b.severity, reverse=True)
    return blockers[:8]


def summarize_breakthroughs(state: dict):
    bts = sorted(state["breakthroughs"], key=lambda b: b.feasibility_if_solved, reverse=True)
    return bts[:8]


def summarize_bridges(db: Session, workspace_id: int):
    return bridges(db, workspace_id)


def summarize_hypotheses(state: dict):
    return sorted(state["hypotheses"], key=lambda h: h.confidence, reverse=True)[:8]


def summarize_experiments(state: dict):
    exps = sorted(state["experiments"], key=lambda e: 0 if e.status == "completed" else 1, reverse=True)
    return exps[:8]


def summarize_plausibility(db: Session, workspace_id: int):
    return plausibility_report(db, workspace_id)


def _reference_pack(
    claim_ids: list[int] | None = None,
    node_ids: list[int] | None = None,
    source_ids: list[int] | None = None,
    chunk_ids: list[int] | None = None,
):
    return {
        "claim_ids": claim_ids or [],
        "node_ids": node_ids or [],
        "source_ids": source_ids or [],
        "source_chunk_ids": chunk_ids or [],
    }


def generate_research_brief(db: Session, workspace_id: int, target_node_id: int | None = None, options: dict | None = None):
    ws = db.get(Workspace, workspace_id)
    if not ws:
        return None
    state = collect_relevant_graph_state(db, workspace_id, target_node_id)

    support = rank_supporting_evidence(state)
    contradictions = rank_contradictions(state)
    blockers = summarize_blockers(state)
    breakthroughs = summarize_breakthroughs(state)
    bridge_items = summarize_bridges(db, workspace_id)
    hypotheses = summarize_hypotheses(state)
    experiments = summarize_experiments(state)
    plausibility = summarize_plausibility(db, workspace_id)
    program = analysis_program(db, workspace_id)

    top_domains = sorted(state["domain_tags"], key=lambda d: d.confidence, reverse=True)[:6]
    key_sources = state["sources"][:6]

    sections = {
        "executive_summary": {
            "text": f"Workspace '{ws.title}' currently has {len(state['claims'])} extracted claims, {len(blockers)} blockers, and plausibility {plausibility['plausibility_score']}.",
            "status": "supported" if support else "unresolved",
            "references": _reference_pack(
                claim_ids=[c.id for _, c, _ in support[:3]],
                source_ids=[s.id for s in key_sources[:3]],
                chunk_ids=[c.source_chunk_id for _, c, _ in support[:3] if c.source_chunk_id],
            ),
        },
        "core_concept": {
            "text": f"Objective: {ws.objective or 'No explicit objective provided.'} Root question: {ws.root_question or 'Not specified.'}",
            "status": "supported",
            "references": _reference_pack(node_ids=[target_node_id] if target_node_id else []),
        },
        "evidence_support": {
            "items": [
                {
                    "claim_id": c.id,
                    "statement": c.statement,
                    "score": s,
                    "confidence": c.confidence,
                    "evidence_strength": c.evidence_strength,
                    "trace": {
                        "chunk_id": c.source_chunk_id,
                        "source_ids": json.loads(c.supporting_source_ids_json or "[]"),
                    },
                }
                for s, c, _ in support
            ],
            "status": "supported" if support else "unresolved",
            "references": _reference_pack(claim_ids=[c.id for _, c, _ in support], chunk_ids=[c.source_chunk_id for _, c, _ in support if c.source_chunk_id]),
        },
        "contradictions_constraints": {
            "items": [{"claim_id": c.id, "statement": c.statement, "type": c.claim_type, "confidence": c.confidence} for c in contradictions],
            "status": "contradicted" if contradictions else "unresolved",
            "references": _reference_pack(claim_ids=[c.id for c in contradictions], chunk_ids=[c.source_chunk_id for c in contradictions if c.source_chunk_id]),
        },
        "main_blockers": {
            "items": [{"id": b.id, "title": b.title, "severity": b.severity, "reason": b.description} for b in blockers],
            "status": "supported" if blockers else "unresolved",
            "references": _reference_pack(node_ids=[b.affected_node_id for b in blockers]),
        },
        "prerequisite_breakthroughs": {
            "items": [{"id": b.id, "title": b.title, "domain": b.domain, "linked_blocker_id": b.linked_blocker_id} for b in breakthroughs],
            "status": "supported" if breakthroughs else "unresolved",
            "references": _reference_pack(node_ids=[b.linked_blocker_id for b in breakthroughs]),
        },
        "cross_domain_opportunities": {
            "items": [{"bridge": b.get("bridge"), "confidence": b.get("confidence"), "speculative": b.get("speculative", True)} for b in bridge_items],
            "status": "speculative",
            "references": _reference_pack(source_ids=[s.id for s in key_sources], chunk_ids=[c.id for c in state["chunks"][:6]]),
        },
        "hypotheses_worth_exploring": {
            "items": [{"id": h.id, "title": h.title, "confidence": h.confidence, "status": h.status} for h in hypotheses],
            "status": "speculative" if hypotheses else "unresolved",
            "references": _reference_pack(node_ids=[h.parent_node_id for h in hypotheses if h.parent_node_id]),
        },
        "recommended_next_experiments": {
            "items": [
                {
                    "title": e.title,
                    "objective": e.objective,
                    "status": e.status,
                    "leverage_reason": "High leverage if reduces blocker uncertainty" if blockers else "Collect baseline evidence",
                }
                for e in experiments
            ] or [
                {
                    "title": p["subproblem"],
                    "objective": "Reduce top uncertainty",
                    "status": "proposed",
                    "leverage_reason": p.get("reason", "program heuristic"),
                }
                for p in program[:5]
            ],
            "status": "supported" if experiments or program else "unresolved",
            "references": _reference_pack(claim_ids=[c.id for _, c, _ in support[:4]], node_ids=[b.id for b in blockers[:4]]),
        },
        "plausibility_assessment": {
            "plausibility": plausibility,
            "status": "supported",
            "references": _reference_pack(claim_ids=[c.id for _, c, _ in support[:6]]),
        },
        "open_questions": {
            "items": [
                "Which contradictions are data-quality artifacts vs true constraints?",
                "Which assumptions remain untested in extracted chunks?",
                "Which blocker has strongest evidence-weighted reduction path?",
            ],
            "status": "unresolved",
            "references": _reference_pack(claim_ids=[c.id for c in contradictions[:5]], chunk_ids=[c.source_chunk_id for c in contradictions[:5] if c.source_chunk_id]),
        },
        "source_evidence_trace": {
            "sources": [{"id": s.id, "title": s.title, "format": s.content_format, "parse_status": s.parse_status, "extraction_status": s.extraction_status} for s in key_sources],
            "chunks": [{"id": c.id, "stable_chunk_id": c.stable_chunk_id, "source_id": c.source_id, "section_title": c.section_title} for c in state["chunks"][:12]],
            "provenance_samples": [
                {
                    "id": p.id,
                    "entity_type": p.entity_type,
                    "entity_id": p.entity_id,
                    "source_id": p.source_id,
                    "source_chunk_id": p.source_chunk_id,
                    "source_span": p.source_span,
                    "method": p.extraction_method,
                    "stage": p.extraction_stage,
                    "review_state": p.review_state,
                    "authored_mode": p.authored_mode,
                }
                for p in state["provenances"][:20]
            ],
            "status": "supported",
            "references": _reference_pack(source_ids=[s.id for s in key_sources], chunk_ids=[c.id for c in state["chunks"][:12]]),
        },
    }

    summary = sections["executive_summary"]["text"]
    brief = {
        "generated_at": datetime.utcnow().isoformat(),
        "workspace_id": workspace_id,
        "target_node_id": target_node_id,
        "options": options or {},
        "section_order": [
            "executive_summary",
            "core_concept",
            "evidence_support",
            "contradictions_constraints",
            "main_blockers",
            "prerequisite_breakthroughs",
            "cross_domain_opportunities",
            "hypotheses_worth_exploring",
            "recommended_next_experiments",
            "plausibility_assessment",
            "open_questions",
            "source_evidence_trace",
        ],
        "sections": sections,
    }

    rb = ResearchBrief(
        workspace_id=workspace_id,
        target_node_id=target_node_id,
        title=f"Research Brief: {ws.title}",
        summary=summary,
        brief_json=json.dumps(brief),
        overall_plausibility=plausibility["plausibility_score"],
    )
    db.add(rb)
    db.commit()
    db.refresh(rb)
    return rb


def refresh_research_brief(db: Session, brief_id: int):
    brief = db.get(ResearchBrief, brief_id)
    if not brief:
        return None
    new_brief = generate_research_brief(db, brief.workspace_id, brief.target_node_id)
    return new_brief
