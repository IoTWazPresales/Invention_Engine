from typing import Any

from pydantic import BaseModel


class WorkspaceCreate(BaseModel):
    title: str
    description: str = ""
    root_question: str = ""
    objective: str = ""


class NodeCreate(BaseModel):
    workspace_id: int
    layer_id: int | None = None
    type: str
    title: str
    summary: str = ""
    body: str = ""
    status: str = "unresolved"
    confidence: float = 0.5
    plausibility_score: float = 0.3
    x: float = 0
    y: float = 0
    metadata_json: str = "{}"


class NodePatch(BaseModel):
    title: str | None = None
    summary: str | None = None
    body: str | None = None
    status: str | None = None
    confidence: float | None = None
    plausibility_score: float | None = None
    x: float | None = None
    y: float | None = None
    metadata_json: str | None = None


class EdgeCreate(BaseModel):
    workspace_id: int
    source_node_id: int
    target_node_id: int
    type: str
    label: str = ""
    weight: float = 0.5
    metadata_json: str = "{}"


class SourceCreate(BaseModel):
    workspace_id: int
    title: str
    authors: str = ""
    url: str = ""
    citation: str = ""
    notes: str = ""
    source_type: str = "paper_summary"
    publication_year: int | None = None
    raw_content: str = ""
    content_format: str = "text"


class SourceIngestRequest(BaseModel):
    workspace_id: int
    title: str
    content: str = ""
    source_type: str = "pasted_text"
    content_format: str = "text"
    url: str = ""
    notes: str = ""


class ClaimCreate(BaseModel):
    workspace_id: int
    node_id: int | None = None
    statement: str
    claim_type: str = "supported"
    confidence: float = 0.5
    evidence_strength: float = 0.5
    novelty_score: float = 0.5
    assumptions_json: str = "[]"
    variables_json: str = "[]"
    implications_json: str = "[]"
    contradiction_targets_json: str = "[]"
    supporting_source_ids_json: str = "[]"


class BlockerCreate(BaseModel):
    workspace_id: int
    title: str
    description: str = ""
    blocker_type: str = "constraint"
    severity: float = 0.6
    affected_node_id: int
    required_domains_json: str = "[]"
    possible_solution_paths_json: str = "[]"


class BreakthroughCreate(BaseModel):
    workspace_id: int
    title: str
    description: str = ""
    domain: str = "general"
    linked_blocker_id: int
    feasibility_if_solved: float = 0.7
    status: str = "proposed"
    related_node_ids_json: str = "[]"


class HypothesisCreate(BaseModel):
    workspace_id: int
    title: str
    statement: str
    rationale: str = ""
    status: str = "speculative"
    confidence: float = 0.4
    parent_node_id: int | None = None
    related_claim_ids_json: str = "[]"
    required_breakthrough_ids_json: str = "[]"
    proposed_tests_json: str = "[]"


class ExperimentCreate(BaseModel):
    workspace_id: int
    title: str
    objective: str = ""
    method: str = ""
    variables_json: str = "[]"
    expected_outcomes_json: str = "[]"
    status: str = "proposed"
    linked_hypothesis_id: int | None = None
    linked_node_id: int | None = None


class AgentRunCreate(BaseModel):
    workspace_id: int
    node_id: int | None = None
    agent_id: int
    prompt: str
    context: dict[str, Any] | None = None


class LinkProposalReview(BaseModel):
    decision: str
    review_notes: str = ""
    edited_edge_type: str | None = None


class MergeProposalReview(BaseModel):
    decision: str
    review_notes: str = ""


class ResearchBriefCreate(BaseModel):
    target_node_id: int | None = None
    options: dict[str, Any] | None = None


class CurrentStateReportCreate(BaseModel):
    target_node_id: int | None = None
    options: dict[str, Any] | None = None


class RetrievalPlanCreate(BaseModel):
    root_concept: str | None = None
    objective: str | None = None


class RetrievalRunCreate(BaseModel):
    session_id: int
    max_candidates_per_query: int = 3


class RetrievalExpandCreate(BaseModel):
    rationale: str = "Coverage gap expansion"
    domains: list[str] = []


class RetrievalCandidateAcceptRequest(BaseModel):
    auto_extract: bool = True


class RetrievalCandidateRejectRequest(BaseModel):
    reason: str = ""


class InventionBootRequest(BaseModel):
    invention_target: str
    objective: str = ""
    mode: str = "map_only"
    retrieval_depth: int = 2
    grounded_only: bool = True
    council_mode: str = "grounded"


class ProviderConfigPatch(BaseModel):
    provider: str
    enabled: bool = False
    api_key: str = ""
    model: str = ""


class CouncilRunRequest(BaseModel):
    prompt: str
    mode: str = "grounded"
