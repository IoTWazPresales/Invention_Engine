import json
from datetime import datetime

from fastapi import Depends, FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy.orm import Session

from app.core.constants import AGENT_ROLES, DEFAULT_LAYERS
from app.db.session import Base, engine, get_db
from app.models.models import (
    Agent,
    AgentRun,
    Artifact,
    BenchmarkExpectation,
    Blocker,
    BreakthroughRequirement,
    ChunkDomainTag,
    Claim,
    Edge,
    Equation,
    EvaluationReport,
    Experiment,
    ExtractedAssumption,
    Hypothesis,
    Layer,
    LinkProposal,
    CoverageGap,
    MergeProposal,
    Node,
    NormalizedTerm,
    ProvenanceRecord,
    CurrentStateReport,
    RetrievalQuery,
    RetrievalSession,
    RetrievedSourceCandidate,
    ResearchBrief,
    SearchExpansionDecision,
    Source,
    SourceChunk,
    SourceSection,
    Workspace,
)
from app.schemas.schemas import (
    AgentRunCreate,
    BlockerCreate,
    BreakthroughCreate,
    ClaimCreate,
    EdgeCreate,
    ExperimentCreate,
    HypothesisCreate,
    LinkProposalReview,
    MergeProposalReview,
    NodeCreate,
    NodePatch,
    CurrentStateReportCreate,
    RetrievalExpandCreate,
    RetrievalCandidateAcceptRequest,
    RetrievalCandidateRejectRequest,
    RetrievalPlanCreate,
    RetrievalRunCreate,
    InventionBootRequest,
    ProviderConfigPatch,
    CouncilRunRequest,
    SourceCreate,
    SourceIngestRequest,
    ResearchBriefCreate,
    WorkspaceCreate,
)
from app.services.agent_runtime import ADAPTERS
from app.services.benchmark_seed import seed_benchmark_workspaces
from app.services.current_state import generate_current_state_report
from app.services.discovery_engine import (
    analysis_program,
    analyze_blockers,
    blocker_transparency,
    bridges,
    generate_hypothesis,
    map_breakthroughs,
    plausibility_report,
)
from app.services.evaluation import run_workspace_evaluation
from app.services.extraction_pipeline import (
    extract_pdf_text,
    review_link_proposal,
    review_merge_proposal,
    run_extraction_pipeline,
)
from app.services.provenance import add_provenance
from app.services.research_brief import generate_research_brief, refresh_research_brief
from app.services.retrieval_engine import (
    accept_retrieval_candidate,
    build_retrieval_plan,
    expand_retrieval,
    reject_retrieval_candidate,
    run_retrieval,
)
from app.services.engine_orchestrator import (
    boot_invention_engine,
    ENGINE_ACTIVITY,
    PROVIDER_SETTINGS,
    COUNCIL_CONFIG,
    run_agent_council,
)

app = FastAPI(title="Discovery OS API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3010", "http://127.0.0.1:3010"],
    allow_origin_regex=r"http://(localhost|127\.0\.0\.1):\d+",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

Base.metadata.create_all(bind=engine)


def model_to_dict(model):
    return {c.name: getattr(model, c.name) for c in model.__table__.columns}


def ensure_agents_seeded(db: Session):
    created = False
    for role in AGENT_ROLES:
        key = role.lower().replace(" ", "_")
        if not db.query(Agent).filter(Agent.key == key).first():
            db.add(Agent(key=key, name=role, provider="openai", description=f"{role} agent", role=role, enabled=True))
            created = True
    if created:
        db.commit()


@app.on_event("startup")
def ensure_agents():
    db = next(get_db())
    try:
        ensure_agents_seeded(db)
    finally:
        db.close()


@app.post("/workspaces")
def create_workspace(payload: WorkspaceCreate, db: Session = Depends(get_db)):
    ws = Workspace(**payload.model_dump())
    db.add(ws)
    db.flush()
    for idx, (key, title, desc) in enumerate(DEFAULT_LAYERS, start=1):
        db.add(Layer(workspace_id=ws.id, key=key, title=title, order=idx, description=desc))
    db.flush()
    root_layer = db.query(Layer).filter(Layer.workspace_id == ws.id, Layer.order == 1).first()
    root = Node(workspace_id=ws.id, layer_id=root_layer.id, type="concept", title=payload.title, summary=payload.root_question, status="unresolved", confidence=0.4, plausibility_score=0.25)
    db.add(root)
    db.commit()
    db.refresh(ws)
    return model_to_dict(ws)


@app.post("/engine/start")
def start_invention_engine(payload: InventionBootRequest, db: Session = Depends(get_db)):
    ws = Workspace(
        title=payload.invention_target.strip(),
        description=f"Invention boot sequence for {payload.invention_target.strip()}",
        root_question=payload.objective.strip() or f"What are the current blockers for {payload.invention_target.strip()}?",
        objective=payload.objective.strip() or "Map reality first before solution attempts.",
    )
    db.add(ws)
    db.flush()
    for idx, (key, title, desc) in enumerate(DEFAULT_LAYERS, start=1):
        db.add(Layer(workspace_id=ws.id, key=key, title=title, order=idx, description=desc))
    db.flush()
    root_layer = db.query(Layer).filter(Layer.workspace_id == ws.id, Layer.order == 1).first()
    db.add(
        Node(
            workspace_id=ws.id,
            layer_id=root_layer.id if root_layer else None,
            type="concept",
            title=payload.invention_target.strip(),
            summary=ws.root_question,
            status="mapping",
            confidence=0.44,
            plausibility_score=0.26,
        )
    )
    db.commit()
    db.refresh(ws)
    try:
        result = boot_invention_engine(db, ws.id, payload.invention_target.strip(), payload.objective.strip())
    except Exception as exc:
        ENGINE_ACTIVITY.setdefault(ws.id, []).append(
            {"stage": "boot", "detail": f"Auto-launch failed: {exc}", "status": "failed", "timestamp": datetime.utcnow().isoformat(), "payload": {}}
        )
        return {"status": "failed", "workspace_id": ws.id, "error": str(exc), "activity": ENGINE_ACTIVITY.get(ws.id, [])}
    result["workspace"] = model_to_dict(ws)
    return result


@app.get("/workspaces/{workspace_id}/engine/activity")
def get_engine_activity(workspace_id: int):
    return {"workspace_id": workspace_id, "activity": ENGINE_ACTIVITY.get(workspace_id, [])}


@app.get("/providers/settings")
def get_provider_settings():
    safe = {
        p: {
            "enabled": cfg.get("enabled", False),
            "model": cfg.get("model", ""),
            "has_api_key": bool(cfg.get("api_key")),
        }
        for p, cfg in PROVIDER_SETTINGS.items()
    }
    return {"providers": safe, "council": COUNCIL_CONFIG}


@app.post("/providers/settings")
def patch_provider_settings(payload: ProviderConfigPatch):
    provider = payload.provider.lower().strip()
    if provider not in PROVIDER_SETTINGS:
        raise HTTPException(404, "Unknown provider")
    if payload.model:
        PROVIDER_SETTINGS[provider]["model"] = payload.model
    PROVIDER_SETTINGS[provider]["enabled"] = payload.enabled
    if payload.api_key:
        PROVIDER_SETTINGS[provider]["api_key"] = payload.api_key.strip()
    return {"ok": True, "provider": provider, "has_api_key": bool(PROVIDER_SETTINGS[provider].get("api_key"))}


@app.post("/workspaces/{workspace_id}/agent-council/run")
def run_council(workspace_id: int, payload: CouncilRunRequest, db: Session = Depends(get_db)):
    try:
        return run_agent_council(db, workspace_id, payload.prompt, mode=payload.mode)
    except ValueError:
        raise HTTPException(404, "Workspace not found")


@app.get("/workspaces")
def list_workspaces(db: Session = Depends(get_db)):
    return [model_to_dict(w) for w in db.query(Workspace).order_by(Workspace.updated_at.desc()).all()]


@app.get("/workspaces/{workspace_id}")
def get_workspace(workspace_id: int, db: Session = Depends(get_db)):
    ws = db.get(Workspace, workspace_id)
    if not ws:
        raise HTTPException(404, "Workspace not found")
    return model_to_dict(ws)


@app.get("/workspaces/{workspace_id}/layers")
def get_layers(workspace_id: int, db: Session = Depends(get_db)):
    return [model_to_dict(l) for l in db.query(Layer).filter(Layer.workspace_id == workspace_id).order_by(Layer.order).all()]


@app.get("/workspaces/{workspace_id}/nodes")
def get_nodes(workspace_id: int, db: Session = Depends(get_db)):
    return [model_to_dict(n) for n in db.query(Node).filter(Node.workspace_id == workspace_id).all()]


@app.post("/nodes")
def create_node(payload: NodeCreate, db: Session = Depends(get_db)):
    n = Node(**payload.model_dump())
    db.add(n)
    db.commit()
    db.refresh(n)
    add_provenance(db, n.workspace_id, "node", n.id, extraction_stage="manual", extraction_method="manual_node_create", confidence=n.confidence, authored_mode="user_authored")
    db.commit()
    return model_to_dict(n)


@app.patch("/nodes/{node_id}")
def patch_node(node_id: int, payload: NodePatch, db: Session = Depends(get_db)):
    n = db.get(Node, node_id)
    if not n:
        raise HTTPException(404, "Node not found")
    for k, v in payload.model_dump(exclude_none=True).items():
        setattr(n, k, v)
    db.commit()
    db.refresh(n)
    return model_to_dict(n)


@app.delete("/nodes/{node_id}")
def delete_node(node_id: int, db: Session = Depends(get_db)):
    n = db.get(Node, node_id)
    if n:
        db.delete(n)
        db.commit()
    return {"ok": True}


@app.get("/workspaces/{workspace_id}/edges")
def get_edges(workspace_id: int, db: Session = Depends(get_db)):
    return [model_to_dict(e) for e in db.query(Edge).filter(Edge.workspace_id == workspace_id).all()]


@app.post("/edges")
def create_edge(payload: EdgeCreate, db: Session = Depends(get_db)):
    e = Edge(**payload.model_dump())
    db.add(e)
    db.commit()
    db.refresh(e)
    return model_to_dict(e)


@app.delete("/edges/{edge_id}")
def delete_edge(edge_id: int, db: Session = Depends(get_db)):
    e = db.get(Edge, edge_id)
    if e:
        db.delete(e)
        db.commit()
    return {"ok": True}


@app.get("/workspaces/{workspace_id}/sources")
def list_sources(workspace_id: int, db: Session = Depends(get_db)):
    return [model_to_dict(s) for s in db.query(Source).filter(Source.workspace_id == workspace_id).all()]


@app.post("/sources")
def create_source(payload: SourceCreate, db: Session = Depends(get_db)):
    s = Source(**payload.model_dump(), cleaned_text=payload.raw_content)
    db.add(s)
    db.commit()
    db.refresh(s)
    add_provenance(db, s.workspace_id, "source", s.id, source_id=s.id, extraction_stage="ingest", extraction_method="source_create", confidence=0.95, authored_mode="user_authored")
    db.commit()
    return model_to_dict(s)


@app.post("/sources/ingest")
def ingest_source(payload: SourceIngestRequest, db: Session = Depends(get_db)):
    s = Source(
        workspace_id=payload.workspace_id,
        title=payload.title,
        source_type=payload.source_type,
        url=payload.url,
        notes=payload.notes,
        raw_content=payload.content,
        cleaned_text="",
        content_format=payload.content_format,
        parse_status="pending",
        extraction_status="pending",
        ingestion_metadata_json=json.dumps({"ingest_kind": payload.source_type}),
    )
    db.add(s)
    db.commit()
    db.refresh(s)
    add_provenance(db, s.workspace_id, "source", s.id, source_id=s.id, extraction_stage="raw_source_acquisition", extraction_method="ingest_source_content", confidence=0.9, authored_mode="user_authored")
    db.commit()
    return model_to_dict(s)


@app.post("/sources/upload")
async def upload_source(
    workspace_id: int = Form(...),
    title: str = Form(...),
    source_type: str = Form("uploaded_file"),
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
):
    content = await file.read()
    filename = file.filename or "uploaded"
    ext = filename.lower().split(".")[-1] if "." in filename else "txt"
    if ext == "pdf":
        raw = extract_pdf_text(content)
        fmt = "pdf"
    elif ext in ["html", "htm"]:
        raw = content.decode("utf-8", errors="ignore")
        fmt = "html"
    else:
        raw = content.decode("utf-8", errors="ignore")
        fmt = "markdown" if ext in ["md", "markdown"] else "text"

    s = Source(
        workspace_id=workspace_id,
        title=title,
        source_type=source_type,
        raw_content=raw,
        content_format=fmt,
        ingestion_metadata_json=json.dumps({"filename": filename, "bytes": len(content)}),
        parse_status="pending",
        extraction_status="pending",
    )
    db.add(s)
    db.commit()
    db.refresh(s)
    add_provenance(db, workspace_id, "source", s.id, source_id=s.id, extraction_stage="raw_source_acquisition", extraction_method=f"upload_{fmt}", confidence=0.92, authored_mode="user_authored")
    db.commit()
    return model_to_dict(s)


@app.post("/sources/{source_id}/extract")
def extract_source(source_id: int, db: Session = Depends(get_db)):
    source = db.get(Source, source_id)
    if not source:
        raise HTTPException(404, "Source not found")
    result = run_extraction_pipeline(db, source)
    return {
        "source_id": source.id,
        "sections_created": result.sections_created,
        "chunks_created": result.chunks_created,
        "claims_created": result.claims_created,
        "equations_created": result.equations_created,
        "assumptions_created": result.assumptions_created,
        "domains_created": result.domains_created,
        "normalized_terms_created": result.normalized_terms_created,
        "merge_proposals_created": result.merge_proposals_created,
        "link_proposals_created": result.link_proposals_created,
        "stages": [
            "raw_source_acquisition",
            "text_normalization",
            "document_segmentation",
            "section_detection",
            "chunk_creation",
            "claim_extraction",
            "equation_extraction",
            "assumption_extraction",
            "domain_tagging",
            "relationship_classification",
            "candidate_link_proposal",
            "normalization_dedupe_alias_resolution",
            "provenance_persistence",
        ],
    }


@app.get("/sources/{source_id}/sections")
def list_source_sections(source_id: int, db: Session = Depends(get_db)):
    return [model_to_dict(s) for s in db.query(SourceSection).filter(SourceSection.source_id == source_id).order_by(SourceSection.ordinal).all()]


@app.get("/sources/{source_id}/chunks")
def list_source_chunks(source_id: int, db: Session = Depends(get_db)):
    return [model_to_dict(c) for c in db.query(SourceChunk).filter(SourceChunk.source_id == source_id).order_by(SourceChunk.ordinal).all()]


@app.get("/sources/{source_id}/assumptions")
def list_assumptions(source_id: int, db: Session = Depends(get_db)):
    return [model_to_dict(a) for a in db.query(ExtractedAssumption).filter(ExtractedAssumption.source_id == source_id).all()]


@app.get("/sources/{source_id}/domain-tags")
def list_domain_tags(source_id: int, db: Session = Depends(get_db)):
    return [model_to_dict(d) for d in db.query(ChunkDomainTag).filter(ChunkDomainTag.source_id == source_id).all()]


@app.get("/sources/{source_id}/normalized-terms")
def list_normalized_terms(source_id: int, db: Session = Depends(get_db)):
    return [model_to_dict(t) for t in db.query(NormalizedTerm).filter(NormalizedTerm.source_id == source_id).all()]


@app.get("/workspaces/{workspace_id}/merge-proposals")
def list_merge_proposals(workspace_id: int, db: Session = Depends(get_db)):
    return [model_to_dict(m) for m in db.query(MergeProposal).filter(MergeProposal.workspace_id == workspace_id).all()]


@app.post("/merge-proposals/{proposal_id}/review")
def review_merge(proposal_id: int, payload: MergeProposalReview, db: Session = Depends(get_db)):
    proposal = review_merge_proposal(db, proposal_id, payload.decision, payload.review_notes)
    if not proposal:
        raise HTTPException(404, "Merge proposal not found")
    return model_to_dict(proposal)


@app.get("/workspaces/{workspace_id}/claims")
def list_claims(workspace_id: int, db: Session = Depends(get_db)):
    return [model_to_dict(c) for c in db.query(Claim).filter(Claim.workspace_id == workspace_id).all()]


@app.post("/claims")
def create_claim(payload: ClaimCreate, db: Session = Depends(get_db)):
    c = Claim(**payload.model_dump())
    db.add(c)
    db.commit()
    db.refresh(c)
    add_provenance(db, c.workspace_id, "claim", c.id, extraction_stage="manual", extraction_method="manual_claim_create", confidence=c.confidence, authored_mode="user_authored")
    db.commit()
    return model_to_dict(c)


@app.get("/workspaces/{workspace_id}/blockers")
def list_blockers(workspace_id: int, db: Session = Depends(get_db)):
    return [model_to_dict(b) for b in db.query(Blocker).filter(Blocker.workspace_id == workspace_id).all()]


@app.post("/blockers")
def create_blocker(payload: BlockerCreate, db: Session = Depends(get_db)):
    b = Blocker(**payload.model_dump())
    db.add(b)
    db.commit()
    db.refresh(b)
    add_provenance(db, b.workspace_id, "blocker", b.id, extraction_stage="manual", extraction_method="manual_blocker_create", confidence=0.8, authored_mode="user_authored")
    db.commit()
    return model_to_dict(b)


@app.get("/workspaces/{workspace_id}/breakthroughs")
def list_breakthroughs(workspace_id: int, db: Session = Depends(get_db)):
    return [model_to_dict(b) for b in db.query(BreakthroughRequirement).filter(BreakthroughRequirement.workspace_id == workspace_id).all()]


@app.post("/breakthroughs")
def create_breakthrough(payload: BreakthroughCreate, db: Session = Depends(get_db)):
    b = BreakthroughRequirement(**payload.model_dump())
    db.add(b)
    db.commit()
    db.refresh(b)
    add_provenance(db, b.workspace_id, "breakthrough", b.id, extraction_stage="manual", extraction_method="manual_breakthrough_create", confidence=0.75, authored_mode="user_authored")
    db.commit()
    return model_to_dict(b)


@app.get("/workspaces/{workspace_id}/hypotheses")
def list_hypotheses(workspace_id: int, db: Session = Depends(get_db)):
    return [model_to_dict(h) for h in db.query(Hypothesis).filter(Hypothesis.workspace_id == workspace_id).all()]


@app.post("/hypotheses")
def create_hypothesis(payload: HypothesisCreate, db: Session = Depends(get_db)):
    h = Hypothesis(**payload.model_dump())
    db.add(h)
    db.commit()
    db.refresh(h)
    add_provenance(db, h.workspace_id, "hypothesis", h.id, extraction_stage="manual", extraction_method="manual_hypothesis_create", confidence=h.confidence, authored_mode="user_authored")
    db.commit()
    return model_to_dict(h)


@app.get("/workspaces/{workspace_id}/experiments")
def list_experiments(workspace_id: int, db: Session = Depends(get_db)):
    return [model_to_dict(e) for e in db.query(Experiment).filter(Experiment.workspace_id == workspace_id).all()]


@app.post("/experiments")
def create_experiment(payload: ExperimentCreate, db: Session = Depends(get_db)):
    e = Experiment(**payload.model_dump())
    db.add(e)
    db.commit()
    db.refresh(e)
    return model_to_dict(e)


@app.post("/agent-runs")
def create_agent_run(payload: AgentRunCreate, db: Session = Depends(get_db)):
    ensure_agents_seeded(db)
    agent = db.get(Agent, payload.agent_id)
    if not agent:
        raise HTTPException(404, "Agent not found")
    adapter = ADAPTERS.get(agent.provider, ADAPTERS["openai"])
    result = adapter.run(payload.prompt, {"role": agent.role, **(payload.context or {})})
    run = AgentRun(
        workspace_id=payload.workspace_id,
        node_id=payload.node_id,
        agent_id=agent.id,
        prompt=payload.prompt,
        result_summary=result.summary,
        result_body=json.dumps(result.structured_output, indent=2),
        structured_output_json=json.dumps(result.structured_output),
        status="completed",
        completed_at=datetime.utcnow(),
    )
    db.add(run)
    db.flush()
    artifact = Artifact(workspace_id=payload.workspace_id, node_id=payload.node_id, type="agent_output", title=f"{agent.role} run", content=result.summary, metadata_json=json.dumps(result.structured_output))
    finding_node = Node(workspace_id=payload.workspace_id, layer_id=None, type="agent_finding", title=f"{agent.role} finding", summary=result.summary, body=json.dumps(result.structured_output), status="speculative", confidence=result.structured_output.get("confidence", 0.5), plausibility_score=0.5)
    db.add_all([artifact, finding_node])
    db.flush()
    add_provenance(db, payload.workspace_id, "agent_finding", finding_node.id, extraction_stage="agent_run", extraction_method="agent_runtime", agent_provider=agent.provider, confidence=result.structured_output.get("confidence", 0.5), authored_mode="model_extracted")
    db.commit()
    db.refresh(run)
    return model_to_dict(run)


@app.get("/workspaces/{workspace_id}/agent-runs")
def list_agent_runs(workspace_id: int, db: Session = Depends(get_db)):
    return [model_to_dict(a) for a in db.query(AgentRun).filter(AgentRun.workspace_id == workspace_id).all()]


@app.get("/agents")
def list_agents(db: Session = Depends(get_db)):
    ensure_agents_seeded(db)
    return [model_to_dict(a) for a in db.query(Agent).all()]


@app.get("/workspaces/{workspace_id}/provenance")
def list_provenance(workspace_id: int, db: Session = Depends(get_db)):
    return [model_to_dict(p) for p in db.query(ProvenanceRecord).filter(ProvenanceRecord.workspace_id == workspace_id).order_by(ProvenanceRecord.timestamp.desc()).all()]


@app.get("/workspaces/{workspace_id}/link-proposals")
def list_link_proposals(workspace_id: int, db: Session = Depends(get_db)):
    return [model_to_dict(lp) for lp in db.query(LinkProposal).filter(LinkProposal.workspace_id == workspace_id).all()]


@app.post("/link-proposals/{proposal_id}/review")
def review_link(proposal_id: int, payload: LinkProposalReview, db: Session = Depends(get_db)):
    proposal = review_link_proposal(db, proposal_id, payload.decision, payload.review_notes, payload.edited_edge_type)
    if not proposal:
        raise HTTPException(404, "Link proposal not found")
    return model_to_dict(proposal)


@app.post("/workspaces/{workspace_id}/analysis/blockers")
def run_blocker_analysis(workspace_id: int, target_node_id: int, db: Session = Depends(get_db)):
    blockers = analyze_blockers(db, workspace_id, target_node_id)
    return [model_to_dict(b) for b in blockers]


@app.get("/workspaces/{workspace_id}/analysis/blockers")
def analysis_blockers(workspace_id: int, db: Session = Depends(get_db)):
    return {
        "items": [model_to_dict(b) for b in db.query(Blocker).filter(Blocker.workspace_id == workspace_id).order_by(Blocker.severity.desc()).all()],
        "transparency": blocker_transparency(db, workspace_id),
    }


@app.get("/workspaces/{workspace_id}/analysis/dependencies")
def analysis_dependencies(workspace_id: int, db: Session = Depends(get_db)):
    map_breakthroughs(db, workspace_id)
    items = db.query(BreakthroughRequirement).filter(BreakthroughRequirement.workspace_id == workspace_id).all()
    return {
        "items": [model_to_dict(b) for b in items],
        "reasons": ["Mapped from blocker.required_domains_json", "One prerequisite per blocker in MVP deterministic mapper"],
        "dependency_chains": [{"breakthrough": b.title, "linked_blocker_id": b.linked_blocker_id, "domain": b.domain} for b in items],
    }


@app.get("/workspaces/{workspace_id}/analysis/plausibility")
def analysis_plausibility(workspace_id: int, db: Session = Depends(get_db)):
    return plausibility_report(db, workspace_id)


@app.get("/workspaces/{workspace_id}/analysis/bridges")
def analysis_bridges(workspace_id: int, db: Session = Depends(get_db)):
    return {"items": bridges(db, workspace_id), "reason": "Bridge candidates derived from node type distribution + claims."}


@app.get("/workspaces/{workspace_id}/analysis/program")
def analysis_research_program(workspace_id: int, db: Session = Depends(get_db)):
    return analysis_program(db, workspace_id)


@app.post("/workspaces/{workspace_id}/analysis/hypotheses")
def analysis_hypothesis(workspace_id: int, blocker_id: int, db: Session = Depends(get_db)):
    hyp = generate_hypothesis(db, workspace_id, blocker_id)
    if not hyp:
        raise HTTPException(404, "Blocker not found")
    return model_to_dict(hyp)


@app.post("/workspaces/{workspace_id}/analysis/current-state")
def analysis_current_state(workspace_id: int, target_node_id: int | None = None, db: Session = Depends(get_db)):
    report = generate_current_state_report(db, workspace_id, target_node_id=target_node_id)
    if not report:
        raise HTTPException(404, "Workspace not found")
    out = model_to_dict(report)
    out["report"] = json.loads(report.report_json or "{}")
    return out


@app.post("/workspaces/{workspace_id}/current-state-reports")
def create_current_state_report(workspace_id: int, payload: CurrentStateReportCreate, db: Session = Depends(get_db)):
    report = generate_current_state_report(db, workspace_id, target_node_id=payload.target_node_id, options=payload.options)
    if not report:
        raise HTTPException(404, "Workspace not found")
    out = model_to_dict(report)
    out["report"] = json.loads(report.report_json or "{}")
    return out


@app.get("/workspaces/{workspace_id}/current-state-reports")
def list_current_state_reports(workspace_id: int, db: Session = Depends(get_db)):
    return [model_to_dict(r) for r in db.query(CurrentStateReport).filter(CurrentStateReport.workspace_id == workspace_id).order_by(CurrentStateReport.updated_at.desc()).all()]


@app.get("/current-state-reports/{report_id}")
def get_current_state_report(report_id: int, db: Session = Depends(get_db)):
    report = db.get(CurrentStateReport, report_id)
    if not report:
        raise HTTPException(404, "Current state report not found")
    out = model_to_dict(report)
    out["report"] = json.loads(report.report_json or "{}")
    return out


@app.post("/workspaces/{workspace_id}/retrieval/plan")
def create_retrieval_plan(workspace_id: int, payload: RetrievalPlanCreate, db: Session = Depends(get_db)):
    session = build_retrieval_plan(db, workspace_id, payload.root_concept, payload.objective)
    if not session:
        raise HTTPException(404, "Workspace not found")
    return model_to_dict(session)


@app.post("/workspaces/{workspace_id}/retrieval/run")
def run_retrieval_session(workspace_id: int, payload: RetrievalRunCreate, db: Session = Depends(get_db)):
    result = run_retrieval(db, workspace_id, payload.session_id, payload.max_candidates_per_query)
    if not result:
        raise HTTPException(404, "Retrieval session not found")
    return result.__dict__


@app.get("/workspaces/{workspace_id}/retrieval/sessions")
def list_retrieval_sessions(workspace_id: int, db: Session = Depends(get_db)):
    return [model_to_dict(s) for s in db.query(RetrievalSession).filter(RetrievalSession.workspace_id == workspace_id).order_by(RetrievalSession.updated_at.desc()).all()]


@app.get("/retrieval-sessions/{session_id}")
def get_retrieval_session(session_id: int, db: Session = Depends(get_db)):
    session = db.get(RetrievalSession, session_id)
    if not session:
        raise HTTPException(404, "Retrieval session not found")
    out = model_to_dict(session)
    out["plan"] = json.loads(session.plan_json or "{}")
    out["coverage_summary"] = json.loads(session.coverage_summary_json or "{}")
    out["queries"] = [model_to_dict(q) for q in db.query(RetrievalQuery).filter(RetrievalQuery.retrieval_session_id == session_id).order_by(RetrievalQuery.priority.asc()).all()]
    out["gaps"] = [model_to_dict(g) for g in db.query(CoverageGap).filter(CoverageGap.retrieval_session_id == session_id).all()]
    out["expansions"] = [model_to_dict(e) for e in db.query(SearchExpansionDecision).filter(SearchExpansionDecision.retrieval_session_id == session_id).all()]
    return out


@app.get("/retrieval-sessions/{session_id}/candidates")
def list_retrieval_candidates(session_id: int, db: Session = Depends(get_db)):
    return [model_to_dict(c) for c in db.query(RetrievedSourceCandidate).filter(RetrievedSourceCandidate.retrieval_session_id == session_id).order_by(RetrievedSourceCandidate.aggregate_score.desc()).all()]


@app.post("/retrieval-candidates/{candidate_id}/accept")
def accept_candidate(candidate_id: int, payload: RetrievalCandidateAcceptRequest, db: Session = Depends(get_db)):
    accepted = accept_retrieval_candidate(db, candidate_id, auto_extract=payload.auto_extract)
    if not accepted:
        raise HTTPException(404, "Retrieval candidate not found")
    candidate, source = accepted
    out = model_to_dict(candidate)
    out["source"] = model_to_dict(source)
    return out


@app.post("/retrieval-candidates/{candidate_id}/reject")
def reject_candidate(candidate_id: int, payload: RetrievalCandidateRejectRequest, db: Session = Depends(get_db)):
    candidate = reject_retrieval_candidate(db, candidate_id, reason=payload.reason)
    if not candidate:
        raise HTTPException(404, "Retrieval candidate not found")
    return model_to_dict(candidate)


@app.post("/retrieval-sessions/{session_id}/expand")
def expand_retrieval_session(session_id: int, payload: RetrievalExpandCreate, db: Session = Depends(get_db)):
    session = db.get(RetrievalSession, session_id)
    if not session:
        raise HTTPException(404, "Retrieval session not found")
    decision = expand_retrieval(db, session.workspace_id, session_id, payload.domains, payload.rationale)
    if not decision:
        raise HTTPException(400, "Unable to expand retrieval session")
    return model_to_dict(decision)




@app.post("/workspaces/{workspace_id}/research-briefs")
def create_research_brief(workspace_id: int, payload: ResearchBriefCreate, db: Session = Depends(get_db)):
    rb = generate_research_brief(db, workspace_id, payload.target_node_id, payload.options)
    if not rb:
        raise HTTPException(404, "Workspace not found")
    return model_to_dict(rb)


@app.get("/workspaces/{workspace_id}/research-briefs")
def list_research_briefs(workspace_id: int, db: Session = Depends(get_db)):
    return [model_to_dict(r) for r in db.query(ResearchBrief).filter(ResearchBrief.workspace_id == workspace_id).order_by(ResearchBrief.updated_at.desc()).all()]


@app.get("/research-briefs/{brief_id}")
def get_research_brief(brief_id: int, db: Session = Depends(get_db)):
    rb = db.get(ResearchBrief, brief_id)
    if not rb:
        raise HTTPException(404, "Research brief not found")
    out = model_to_dict(rb)
    out["brief"] = json.loads(rb.brief_json or "{}")
    return out


@app.post("/research-briefs/{brief_id}/refresh")
def refresh_brief(brief_id: int, db: Session = Depends(get_db)):
    rb = refresh_research_brief(db, brief_id)
    if not rb:
        raise HTTPException(404, "Research brief not found")
    return model_to_dict(rb)


@app.post("/benchmarks/seed")
def seed_benchmarks(reset_existing: bool = False, db: Session = Depends(get_db)):
    ids = seed_benchmark_workspaces(db, reset_existing=reset_existing)
    return {"workspace_ids": ids, "count": len(ids)}


@app.post("/workspaces/{workspace_id}/evaluate")
def evaluate_workspace(workspace_id: int, db: Session = Depends(get_db)):
    report = run_workspace_evaluation(db, workspace_id)
    if not report:
        raise HTTPException(404, "Workspace not found")
    return model_to_dict(report)


@app.get("/workspaces/{workspace_id}/evaluation-reports")
def list_evaluation_reports(workspace_id: int, db: Session = Depends(get_db)):
    return [model_to_dict(r) for r in db.query(EvaluationReport).filter(EvaluationReport.workspace_id == workspace_id).order_by(EvaluationReport.created_at.desc()).all()]


@app.get("/workspaces/{workspace_id}/benchmark-expectations")
def list_benchmark_expectations(workspace_id: int, db: Session = Depends(get_db)):
    return [model_to_dict(e) for e in db.query(BenchmarkExpectation).filter(BenchmarkExpectation.workspace_id == workspace_id).all()]
