import json
from datetime import datetime
from typing import Any

from sqlalchemy.orm import Session

from app.models.models import Edge, Layer, Node, RetrievedSourceCandidate, Workspace
from app.services.agent_runtime import ADAPTERS
from app.services.current_state import generate_current_state_report
from app.services.provenance import add_provenance
from app.services.retrieval_engine import (
    accept_retrieval_candidate,
    build_retrieval_plan,
    run_retrieval,
)

ENGINE_ACTIVITY: dict[int, list[dict[str, Any]]] = {}
PROVIDER_SETTINGS: dict[str, dict[str, Any]] = {
    "openai": {"enabled": False, "api_key": "", "model": "gpt-4.1-mini"},
    "anthropic": {"enabled": False, "api_key": "", "model": "claude-3-5-sonnet"},
    "xai": {"enabled": False, "api_key": "", "model": "grok-2"},
}
COUNCIL_CONFIG: dict[str, Any] = {
    "mode": "grounded",
    "strategy": ["isolation", "collaboration", "challenge", "synthesis"],
}


def _emit(workspace_id: int, stage: str, detail: str, status: str = "running", payload: dict[str, Any] | None = None):
    ENGINE_ACTIVITY.setdefault(workspace_id, []).append(
        {
            "timestamp": datetime.utcnow().isoformat(),
            "stage": stage,
            "detail": detail,
            "status": status,
            "payload": payload or {},
        }
    )


def decompose_concept(concept: str) -> list[str]:
    c = concept.lower()
    seeds = ["fundamentals", "materials", "engineering", "experiments", "constraints"]
    if any(k in c for k in ["reactor", "fusion", "energy"]):
        seeds.extend(["plasma physics", "thermal management", "power systems"])
    if any(k in c for k in ["robot", "prosthetic", "actuator"]):
        seeds.extend(["controls", "biomechanics", "manufacturing"])
    if any(k in c for k in ["flying", "car", "aerospace", "ion"]):
        seeds.extend(["propulsion", "flight dynamics", "safety"])
    return list(dict.fromkeys(seeds))[:10]


def seed_domain_clusters(db: Session, workspace_id: int, root_node_id: int, concept: str) -> list[int]:
    layers = db.query(Layer).filter(Layer.workspace_id == workspace_id).all()
    layer_map = {l.key: l.id for l in layers}
    target_layer = layer_map.get("physics_theory") or (layers[0].id if layers else None)
    created = []
    for idx, domain in enumerate(decompose_concept(concept), start=1):
        node = Node(
            workspace_id=workspace_id,
            layer_id=target_layer,
            type="domain",
            title=domain.title(),
            summary=f"Domain branch inferred from invention target: {domain}",
            status="mapping",
            confidence=0.45,
            x=220 * ((idx % 4) - 1.5),
            y=120 * ((idx // 4) + 1),
            metadata_json=json.dumps({"boot_inferred": True, "source": "concept_decomposition"}),
        )
        db.add(node)
        db.flush()
        db.add(
            Edge(
                workspace_id=workspace_id,
                source_node_id=node.id,
                target_node_id=root_node_id,
                type="branch_of",
                label="boot decomposition",
                weight=0.48,
                metadata_json=json.dumps({"boot_inferred": True}),
            )
        )
        created.append(node.id)
    db.commit()
    return created


def boot_invention_engine(db: Session, workspace_id: int, concept: str, objective: str = "") -> dict[str, Any]:
    ws = db.get(Workspace, workspace_id)
    if not ws:
        raise ValueError("workspace not found")
    root = db.query(Node).filter(Node.workspace_id == workspace_id, Node.type == "concept").order_by(Node.id.asc()).first()
    if not root:
        raise ValueError("root concept node missing")

    _emit(workspace_id, "parse", "Parsing invention objective...")
    ws.title = concept
    ws.root_question = objective or f"What must become true for {concept} to be viable?"
    ws.objective = objective or "Map reality first, then decide next actions."
    root.title = concept
    root.summary = ws.root_question
    db.commit()

    _emit(workspace_id, "decompose", "Decomposing concept into domains...")
    domain_node_ids = seed_domain_clusters(db, workspace_id, root.id, concept)

    _emit(workspace_id, "retrieval", "Searching scholarly sources...")
    session = build_retrieval_plan(db, workspace_id, concept, ws.objective)
    if not session:
        _emit(workspace_id, "retrieval", "Retrieval planning failed", status="failed")
        return {"status": "failed", "reason": "retrieval plan not created"}
    retrieval_result = run_retrieval(db, workspace_id, session.id, max_candidates_per_query=2)
    if not retrieval_result or retrieval_result.candidates_created == 0:
        _emit(workspace_id, "retrieval", "Retrieval completed with no candidates.", status="failed")

    _emit(workspace_id, "ingest", "Accepting and extracting high-confidence evidence...")
    accepted_sources = []
    candidates = (
        db.query(RetrievedSourceCandidate)
        .filter(RetrievedSourceCandidate.retrieval_session_id == session.id)
        .order_by(RetrievedSourceCandidate.aggregate_score.desc())
        .limit(2)
        .all()
    )
    for cand in candidates:
        if cand.aggregate_score < 0.45:
            continue
        accepted = accept_retrieval_candidate(db, cand.id, auto_extract=True)
        if accepted:
            _, source = accepted
            accepted_sources.append(source.id)
    if not accepted_sources:
        _emit(workspace_id, "ingest", "No sources auto-accepted; fallback to map with sparse evidence.", status="failed")

    _emit(workspace_id, "report", "Generating current-state report...")
    report = generate_current_state_report(db, workspace_id)

    add_provenance(
        db,
        workspace_id,
        "workspace",
        workspace_id,
        extraction_stage="engine_boot_sequence",
        extraction_method="boot_invention_engine",
        confidence=0.72,
        authored_mode="rule_extracted",
    )
    db.commit()

    _emit(
        workspace_id,
        "complete",
        "Boot sequence complete.",
        status="completed",
        payload={
            "retrieval_session_id": session.id,
            "accepted_source_ids": accepted_sources,
            "report_id": report.id if report else None,
            "domain_node_ids": domain_node_ids,
            "retrieval_status": retrieval_result.status if retrieval_result else "unknown",
        },
    )
    return {
        "status": "completed",
        "workspace_id": workspace_id,
        "retrieval_session_id": session.id,
        "accepted_source_ids": accepted_sources,
        "report_id": report.id if report else None,
        "activity": ENGINE_ACTIVITY.get(workspace_id, []),
    }


def run_agent_council(db: Session, workspace_id: int, prompt: str, mode: str = "grounded") -> dict[str, Any]:
    ws = db.get(Workspace, workspace_id)
    if not ws:
        raise ValueError("workspace not found")
    claims = db.query(Node).filter(Node.workspace_id == workspace_id).count()
    context = {"workspace": ws.title, "mode": mode, "node_count": claims}
    independent = []
    for provider, adapter in ADAPTERS.items():
        cfg = PROVIDER_SETTINGS.get(provider, {})
        if not cfg.get("enabled") and not cfg.get("api_key"):
            continue
        out = adapter.run(prompt, {"role": f"{mode}-council-{provider}", **context})
        independent.append({"provider": provider, "summary": out.summary, "structured_output": out.structured_output})
    if not independent:
        # fallback to deterministic mock openai for graceful behavior
        out = ADAPTERS["openai"].run(prompt, {"role": f"{mode}-council-openai", **context})
        independent.append({"provider": "openai", "summary": out.summary, "structured_output": out.structured_output, "fallback": True})

    collaboration = {
        "shared_blockers": sorted({b for i in independent for b in i["structured_output"].get("blockers", [])})[:8],
        "shared_domains": sorted({d for i in independent for d in i["structured_output"].get("linked_domains", [])})[:8],
    }
    challenge = {
        "skeptic_notes": [
            "Evidence may be biased toward highly cited domains.",
            "Constraint extraction confidence should be reviewed before solution mode.",
        ],
        "confidence_floor": min(i["structured_output"].get("confidence", 0.5) for i in independent),
    }
    synthesis = {
        "grounded_recommendations": collaboration["shared_blockers"][:4],
        "exploratory_candidates": collaboration["shared_domains"][:4],
        "next_step": "Generate focused blocker analysis from grounded constraints.",
    }
    return {
        "mode": mode,
        "independent": independent,
        "collaboration": collaboration,
        "challenge": challenge,
        "synthesis": synthesis,
    }
