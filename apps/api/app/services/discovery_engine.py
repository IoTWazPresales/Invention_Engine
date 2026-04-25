import json
from collections import Counter

from sqlalchemy.orm import Session

from app.models.models import Blocker, BreakthroughRequirement, Claim, Edge, Hypothesis, Node, ProvenanceRecord
from app.services.provenance import add_provenance


def analyze_blockers(db: Session, workspace_id: int, target_node_id: int):
    target = db.get(Node, target_node_id)
    if not target:
        return []

    templates = [
        ("Thermal limitation", "thermal", 0.82, ["materials", "energy"]),
        ("Manufacturing precision gap", "manufacturing", 0.71, ["fabrication", "metrology"]),
    ]

    created = []
    for t, bt, sev, domains in templates:
        exists = db.query(Blocker).filter(Blocker.workspace_id == workspace_id, Blocker.title == t, Blocker.affected_node_id == target_node_id).first()
        if exists:
            created.append(exists)
            continue

        blocker = Blocker(
            workspace_id=workspace_id,
            title=t,
            description=f"{t} blocks progress on {target.title}.",
            blocker_type=bt,
            severity=sev,
            affected_node_id=target_node_id,
            required_domains_json=json.dumps(domains),
            possible_solution_paths_json=json.dumps(["Bridge from adjacent domain", "New experimental validation"]),
        )
        db.add(blocker)
        db.flush()
        blocker_node = Node(
            workspace_id=workspace_id,
            layer_id=target.layer_id,
            type="blocker",
            title=t,
            summary="Discovery engine generated blocker",
            status="supported",
            confidence=0.7,
            plausibility_score=0.2,
            metadata_json=json.dumps({"blocker_id": blocker.id}),
        )
        db.add(blocker_node)
        db.flush()
        db.add(Edge(workspace_id=workspace_id, source_node_id=blocker_node.id, target_node_id=target_node_id, type="blocked_by", label="blocks target", weight=0.8))
        add_provenance(
            db,
            workspace_id=workspace_id,
            entity_type="blocker",
            entity_id=blocker.id,
            extraction_method="discovery_blocker_analysis",
            confidence=0.7,
        )
        created.append(blocker)
    db.commit()
    return created


def map_breakthroughs(db: Session, workspace_id: int):
    blockers = db.query(Blocker).filter(Blocker.workspace_id == workspace_id).all()
    results = []
    for blocker in blockers:
        existing = db.query(BreakthroughRequirement).filter(
            BreakthroughRequirement.workspace_id == workspace_id,
            BreakthroughRequirement.linked_blocker_id == blocker.id,
        ).first()
        if existing:
            results.append(existing)
            continue

        domain = json.loads(blocker.required_domains_json)[0] if blocker.required_domains_json else "general"
        br = BreakthroughRequirement(
            workspace_id=workspace_id,
            title=f"Enable {blocker.title} mitigation",
            description="Prerequisite breakthrough suggested by dependency mapping.",
            domain=domain,
            linked_blocker_id=blocker.id,
            feasibility_if_solved=0.78,
            related_node_ids_json=json.dumps([blocker.affected_node_id]),
        )
        db.add(br)
        db.flush()
        add_provenance(
            db,
            workspace_id=workspace_id,
            entity_type="breakthrough",
            entity_id=br.id,
            extraction_method="dependency_mapping",
            confidence=0.68,
        )
        results.append(br)
    db.commit()
    return results


def generate_hypothesis(db: Session, workspace_id: int, blocker_id: int):
    blocker = db.get(Blocker, blocker_id)
    if not blocker:
        return None
    hyp = Hypothesis(
        workspace_id=workspace_id,
        title=f"Cross-domain mitigation for {blocker.title}",
        statement="Combining metamaterial pathways with pulsed energy control can reduce blocker severity.",
        rationale="Bridge between materials and energy control subsystems.",
        status="speculative",
        confidence=0.48,
        parent_node_id=blocker.affected_node_id,
        required_breakthrough_ids_json="[]",
        proposed_tests_json=json.dumps(["thermal transient test", "simulation calibration"]),
    )
    db.add(hyp)
    db.flush()
    add_provenance(
        db,
        workspace_id=workspace_id,
        entity_type="hypothesis",
        entity_id=hyp.id,
        extraction_method="hypothesis_generation",
        confidence=hyp.confidence,
    )
    db.commit()
    db.refresh(hyp)
    return hyp


def plausibility_report(db: Session, workspace_id: int):
    claims = db.query(Claim).filter(Claim.workspace_id == workspace_id).all()
    contradiction_pressure = sum(1 for c in claims if c.claim_type == "contradicted") * 0.08
    evidence_support = min(1.0, sum(c.evidence_strength for c in claims) / max(1, len(claims)))
    blockers = db.query(Blocker).filter(Blocker.workspace_id == workspace_id).all()
    dependencies = db.query(BreakthroughRequirement).filter(BreakthroughRequirement.workspace_id == workspace_id).all()
    components = {
        "evidence_support": round(evidence_support, 2),
        "contradiction_pressure": round(min(1.0, contradiction_pressure), 2),
        "known_physics_alignment": 0.58,
        "engineering_feasibility": 0.46,
        "material_feasibility": 0.41,
        "energy_feasibility": 0.43,
        "manufacturability": 0.39,
        "simulation_support": 0.52,
        "dependency_completeness": round(min(1.0, len(dependencies) / max(1, len(blockers) * 2)), 2),
    }
    score = round(sum(components.values()) / len(components), 2)
    return {
        "plausibility_score": score,
        "sub_scores": components,
        "reasons": [
            "Current evidence supports partial feasibility.",
            "Thermal and manufacturing blockers remain high leverage constraints.",
        ],
        "improvement_conditions": [
            "Demonstrate stable thermal operation beyond baseline envelope.",
            "Validate manufacturing tolerance in prototype-scale runs.",
        ],
        "contributing_evidence": [{"claim_id": c.id, "statement": c.statement, "type": c.claim_type} for c in claims[:6]],
        "dependency_chains": [
            {
                "blocker": b.title,
                "breakthroughs": [d.title for d in dependencies if d.linked_blocker_id == b.id],
            }
            for b in blockers
        ],
    }


def analysis_program(db: Session, workspace_id: int):
    blockers = db.query(Blocker).filter(Blocker.workspace_id == workspace_id).all()
    return [
        {
            "priority": i + 1,
            "subproblem": f"Resolve {b.title}",
            "leverage": round(b.severity, 2),
            "uncertainty": round(1 - b.severity / 1.2, 2),
            "reason": f"Severity {b.severity} and linked domains {b.required_domains_json}",
            "dependency_chain": [
                {"blocker": b.title, "requires_domain": d}
                for d in json.loads(b.required_domains_json or "[]")
            ],
        }
        for i, b in enumerate(sorted(blockers, key=lambda x: x.severity, reverse=True))
    ]


def bridges(db: Session, workspace_id: int):
    nodes = db.query(Node).filter(Node.workspace_id == workspace_id).all()
    by_type = Counter(n.type for n in nodes)
    claims = db.query(Claim).filter(Claim.workspace_id == workspace_id).all()
    return [
        {
            "bridge": "material -> energy control",
            "confidence": 0.57,
            "explanation": "Material conductivity and energy pulsing are both present in graph and can be linked via thermal control hypotheses.",
            "speculative": True,
            "contributing_evidence": [c.statement for c in claims[:2]],
            "dependency_chain": ["blocker: thermal limitation", "domain: materials", "domain: energy"],
        },
        {
            "bridge": "simulation -> experiment calibration",
            "confidence": 0.64,
            "explanation": f"Graph includes {by_type.get('simulation', 0)} simulation nodes and {by_type.get('experiment', 0)} experiment nodes.",
            "speculative": False,
            "contributing_evidence": [f"simulation_nodes={by_type.get('simulation', 0)}", f"experiment_nodes={by_type.get('experiment', 0)}"],
            "dependency_chain": ["model", "calibration", "experiment"],
        },
    ]


def blocker_transparency(db: Session, workspace_id: int):
    blockers = db.query(Blocker).filter(Blocker.workspace_id == workspace_id).all()
    claims = db.query(Claim).filter(Claim.workspace_id == workspace_id).all()
    provenance = db.query(ProvenanceRecord).filter(ProvenanceRecord.workspace_id == workspace_id, ProvenanceRecord.entity_type == "blocker").all()
    by_entity = {p.entity_id: p for p in provenance}
    return [
        {
            "blocker": b.title,
            "severity": b.severity,
            "reason": b.description,
            "contributing_evidence": [c.statement for c in claims[:3]],
            "dependency_chain": json.loads(b.required_domains_json or "[]"),
            "provenance": {
                "method": by_entity[b.id].extraction_method if b.id in by_entity else None,
                "confidence": by_entity[b.id].confidence if b.id in by_entity else None,
            },
        }
        for b in blockers
    ]
