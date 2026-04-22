from datetime import datetime
import json

from sqlalchemy.orm import Session

from app.models.models import ProvenanceRecord


def add_provenance(
    db: Session,
    workspace_id: int,
    entity_type: str,
    entity_id: int,
    source_ids: list[int] | None = None,
    source_id: int | None = None,
    source_section_id: int | None = None,
    source_chunk_id: int | None = None,
    source_span: str = "",
    extraction_stage: str = "unknown",
    extraction_method: str = "deterministic_rule",
    agent_provider: str | None = None,
    confidence: float = 0.5,
    review_state: str = "unreviewed",
    human_reviewed: bool = False,
    authored_mode: str = "auto_generated",
):
    rec = ProvenanceRecord(
        workspace_id=workspace_id,
        entity_type=entity_type,
        entity_id=entity_id,
        source_id=source_id,
        source_section_id=source_section_id,
        source_chunk_id=source_chunk_id,
        source_span=source_span,
        source_ids_json=json.dumps(source_ids or ([] if source_id is None else [source_id])),
        extraction_stage=extraction_stage,
        extraction_method=extraction_method,
        agent_provider=agent_provider,
        confidence=confidence,
        timestamp=datetime.utcnow(),
        review_state=review_state,
        human_reviewed=human_reviewed,
        authored_mode=authored_mode,
    )
    db.add(rec)
    return rec
