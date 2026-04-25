import json

from sqlalchemy.orm import Session

from app.core.constants import DEFAULT_LAYERS
from app.models.models import BenchmarkExpectation, Layer, Node, Source, Workspace


BENCHMARK_CASES = [
    {
        "title": "Physics Benchmark: Compact Fusion Confinement",
        "description": "Physics-heavy benchmark for confinement plausibility.",
        "root_question": "What breakthroughs are required for stable compact fusion confinement?",
        "objective": "Map blocker to plasma control prerequisites.",
        "source": {
            "title": "Magnetic confinement scaling review",
            "notes": "Thermal instability may limit confinement duration. Energy loss = P_loss.",
            "source_type": "paper_summary",
            "publication_year": 2024,
        },
        "expectations": {
            "extracted_claims": ["thermal instability", "confinement"],
            "blockers": ["Thermal limitation"],
            "breakthroughs": ["Enable Thermal limitation mitigation"],
            "contradictions": ["inconsistent"],
            "bridges": ["Domain overlap"],
            "plausibility_direction": ["up"],
        },
    },
    {
        "title": "Materials Benchmark: High-Temp Structural Composite",
        "description": "Materials/engineering-heavy benchmark for manufacturability and fatigue.",
        "root_question": "How can we achieve fatigue-resistant high-temp composite manufacturing?",
        "objective": "Map process blockers and enabling fabrication methods.",
        "source": {
            "title": "Composite fatigue under cyclic thermal load",
            "notes": "Material may fail under thermal cycling; fabrication tolerances are limited.",
            "source_type": "study_summary",
            "publication_year": 2023,
        },
        "expectations": {
            "extracted_claims": ["material", "thermal"],
            "blockers": ["Manufacturing precision gap"],
            "breakthroughs": ["Enable Manufacturing precision gap mitigation"],
            "contradictions": ["fails"],
            "bridges": ["Domain overlap"],
            "plausibility_direction": ["up"],
        },
    },
    {
        "title": "Systems Biology Benchmark: Programmable Cell Therapy Control",
        "description": "Systems/biology-heavy benchmark for control and safety dependencies.",
        "root_question": "What must be solved for safe programmable in-vivo cell therapy control loops?",
        "objective": "Infer blockers, dependencies, and bridge concepts across biology and control systems.",
        "source": {
            "title": "Cell-state feedback and metabolic burden constraints",
            "notes": "Biology systems could trigger contradictory cell states if feedback is insufficient.",
            "source_type": "paper_summary",
            "publication_year": 2025,
        },
        "expectations": {
            "extracted_claims": ["biology", "feedback"],
            "blockers": ["Thermal limitation", "Manufacturing precision gap"],
            "breakthroughs": ["Enable"],
            "contradictions": ["contradictory"],
            "bridges": ["Domain overlap"],
            "plausibility_direction": ["up"],
        },
    },
]


def seed_benchmark_workspaces(db: Session, reset_existing: bool = False):
    if reset_existing:
        titles = [c["title"] for c in BENCHMARK_CASES]
        for ws in db.query(Workspace).filter(Workspace.title.in_(titles)).all():
            db.delete(ws)
        db.commit()

    created_ids = []
    for case in BENCHMARK_CASES:
        existing = db.query(Workspace).filter(Workspace.title == case["title"]).first()
        if existing:
            created_ids.append(existing.id)
            continue

        ws = Workspace(
            title=case["title"],
            description=case["description"],
            root_question=case["root_question"],
            objective=case["objective"],
        )
        db.add(ws)
        db.flush()
        for idx, (key, title, desc) in enumerate(DEFAULT_LAYERS, start=1):
            db.add(Layer(workspace_id=ws.id, key=key, title=title, order=idx, description=desc))
        db.flush()
        root_layer = db.query(Layer).filter(Layer.workspace_id == ws.id, Layer.order == 1).first()
        db.add(Node(workspace_id=ws.id, layer_id=root_layer.id, type="concept", title=case["title"], summary=case["root_question"], status="unresolved", confidence=0.45, plausibility_score=0.3))
        db.add(Source(workspace_id=ws.id, **case["source"]))
        for k, v in case["expectations"].items():
            db.add(BenchmarkExpectation(workspace_id=ws.id, expectation_type=k, expected_items_json=json.dumps(v), notes="benchmark expectation"))
        db.flush()
        created_ids.append(ws.id)

    db.commit()
    return created_ids
