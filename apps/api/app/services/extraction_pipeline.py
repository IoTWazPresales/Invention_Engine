import hashlib
import json
import re
from dataclasses import dataclass
from io import BytesIO

import requests
from bs4 import BeautifulSoup
from pypdf import PdfReader
from sqlalchemy.orm import Session

from app.models.models import (
    ChunkDomainTag,
    Claim,
    Edge,
    Equation,
    ExtractedAssumption,
    LinkProposal,
    MergeProposal,
    Node,
    NormalizedTerm,
    Source,
    SourceChunk,
    SourceSection,
)
from app.services.provenance import add_provenance


@dataclass
class ExtractedItem:
    text: str
    kind: str
    confidence: float
    start: int
    end: int


@dataclass
class PipelineOutput:
    source_id: int
    sections_created: int
    chunks_created: int
    claims_created: int
    equations_created: int
    assumptions_created: int
    domains_created: int
    normalized_terms_created: int
    merge_proposals_created: int
    link_proposals_created: int


def ingest_source_content(source: Source, content_override: str = "") -> str:
    if content_override.strip():
        return content_override
    if source.raw_content.strip():
        return source.raw_content
    if source.url:
        try:
            return requests.get(source.url, timeout=20).text
        except Exception:
            return ""
    return " ".join([source.title or "", source.notes or "", source.citation or "", source.authors or ""]).strip()


def extract_pdf_text(file_bytes: bytes) -> str:
    if not file_bytes:
        return ""
    reader = PdfReader(BytesIO(file_bytes))
    pages = []
    for idx, page in enumerate(reader.pages):
        pages.append(f"\n# Page {idx + 1}\n{page.extract_text() or ''}")
    return "\n".join(pages)


def clean_source_text(text: str, content_format: str) -> str:
    if content_format == "html":
        soup = BeautifulSoup(text, "html.parser")
        for tag in soup(["script", "style", "noscript", "header", "footer", "nav"]):
            tag.decompose()
        txt = soup.get_text("\n")
    else:
        txt = text
    txt = re.sub(r"\r", "\n", txt)
    txt = re.sub(r"\n{3,}", "\n\n", txt)
    txt = re.sub(r"[ \t]{2,}", " ", txt)
    return txt.strip()


def section_detection(text: str) -> list[tuple[str, str]]:
    lines = [l.strip() for l in text.splitlines()]
    sections: list[tuple[str, list[str]]] = []
    cur_title = "Introduction"
    cur_lines: list[str] = []
    for line in lines:
        heading = bool(re.match(r"^(#{1,6}\s+.+|[A-Z][A-Z0-9\s\-/]{5,}|\d+\.\s+.+)$", line))
        if heading and cur_lines:
            sections.append((cur_title, cur_lines.copy()))
            cur_lines = []
            cur_title = re.sub(r"^#+\s*", "", line).strip()
        else:
            cur_lines.append(line)
    if cur_lines:
        sections.append((cur_title, cur_lines))
    return [(title, "\n".join(chunk).strip()) for title, chunk in sections if "\n".join(chunk).strip()]


def chunk_text(section_text: str, source_id: int, section_idx: int, max_chars: int = 1000) -> list[dict]:
    chunks = []
    cursor = 0
    idx = 0
    while cursor < len(section_text):
        part = section_text[cursor: cursor + max_chars]
        end = cursor + len(part)
        stable = hashlib.sha1(f"{source_id}:{section_idx}:{idx}:{part[:80]}".encode()).hexdigest()[:18]
        chunks.append({
            "stable_chunk_id": f"src{source_id}_s{section_idx}_c{idx}_{stable}",
            "text": part,
            "start": cursor,
            "end": end,
            "token_estimate": max(1, len(part.split())),
            "ordinal": idx,
        })
        idx += 1
        cursor = end
    return chunks


def segment_document(db: Session, source: Source, cleaned_text: str) -> tuple[list[SourceSection], list[SourceChunk]]:
    sections = section_detection(cleaned_text)
    persisted_sections: list[SourceSection] = []
    persisted_chunks: list[SourceChunk] = []

    for sidx, (title, section_text) in enumerate(sections):
        sec = SourceSection(
            workspace_id=source.workspace_id,
            source_id=source.id,
            section_key=f"src{source.id}_sec{sidx}",
            title=title[:255],
            ordinal=sidx,
            char_start=cleaned_text.find(section_text[: min(40, len(section_text))]),
            char_end=cleaned_text.find(section_text[: min(40, len(section_text))]) + len(section_text),
            metadata_json=json.dumps({"detected": True}),
        )
        db.add(sec)
        db.flush()
        persisted_sections.append(sec)
        for c in chunk_text(section_text, source.id, sidx):
            chunk = SourceChunk(
                workspace_id=source.workspace_id,
                source_id=source.id,
                section_id=sec.id,
                stable_chunk_id=c["stable_chunk_id"],
                section_title=title[:255],
                ordinal=c["ordinal"],
                text=c["text"],
                cleaned_text=c["text"],
                char_start=c["start"],
                char_end=c["end"],
                token_estimate=c["token_estimate"],
                metadata_json=json.dumps({"section_ordinal": sidx}),
            )
            db.add(chunk)
            db.flush()
            persisted_chunks.append(chunk)
            add_provenance(
                db,
                workspace_id=source.workspace_id,
                entity_type="source_chunk",
                entity_id=chunk.id,
                source_id=source.id,
                source_section_id=sec.id,
                source_chunk_id=chunk.id,
                source_span=f"{chunk.char_start}:{chunk.char_end}",
                extraction_stage="chunk_creation",
                extraction_method="rule_segmenter",
                confidence=0.9,
            )
    return persisted_sections, persisted_chunks


def _split_sentences(text: str) -> list[tuple[str, int, int]]:
    spans = []
    for m in re.finditer(r"[^.!?\n][^.!?]*(?:[.!?]|$)", text):
        sentence = m.group(0).strip()
        if sentence:
            spans.append((sentence, m.start(), m.end()))
    return spans


def classify_relationships(text: str) -> str:
    t = text.lower()
    if any(w in t for w in ["contradict", "inconsistent", "opposes"]):
        return "contradicts"
    if any(w in t for w in ["limit", "constraint", "bottleneck", "insufficient", "fails"]):
        return "constrains"
    if any(w in t for w in ["implies", "therefore", "thus"]):
        return "implies"
    if any(w in t for w in ["support", "evidence", "demonstrates"]):
        return "supports"
    return "related_to"


def extract_claims(chunk: SourceChunk) -> list[ExtractedItem]:
    out: list[ExtractedItem] = []
    for sent, start, end in _split_sentences(chunk.cleaned_text):
        rel = classify_relationships(sent)
        if rel in ["supports", "constrains", "contradicts", "implies"]:
            out.append(ExtractedItem(text=sent[:350], kind=rel, confidence=0.58, start=start, end=end))
    return out[:6]


def extract_equations(chunk: SourceChunk) -> list[ExtractedItem]:
    out: list[ExtractedItem] = []
    pattern = re.compile(r"([A-Za-z][A-Za-z0-9_\-]*\s*=\s*[^\n;,]{1,80})")
    for m in pattern.finditer(chunk.text):
        out.append(ExtractedItem(text=m.group(1), kind="equation", confidence=0.62, start=m.start(), end=m.end()))
    return out[:4]


def extract_assumptions(chunk: SourceChunk) -> list[ExtractedItem]:
    out: list[ExtractedItem] = []
    for sent, start, end in _split_sentences(chunk.cleaned_text):
        s = sent.lower()
        if any(x in s for x in ["assume", "assuming", "under the assumption", "suppose", "hypothesis"]):
            out.append(ExtractedItem(text=sent[:300], kind="assumption", confidence=0.6, start=start, end=end))
    return out[:4]


def tag_domains(chunk: SourceChunk) -> list[tuple[str, float]]:
    t = chunk.cleaned_text.lower()
    tags = []
    rules = {
        "energy": ["energy", "power", "thermal", "heat"],
        "materials": ["material", "alloy", "composite", "fabrication"],
        "physics": ["plasma", "confinement", "force", "equation"],
        "biology": ["cell", "protein", "gene", "metabolic"],
        "systems": ["control", "feedback", "architecture", "latency"],
        "simulation": ["model", "simulate", "numerical", "solver"],
    }
    for domain, keys in rules.items():
        hits = sum(1 for k in keys if k in t)
        if hits:
            tags.append((domain, min(0.9, 0.45 + hits * 0.1)))
    return tags or [("general", 0.4)]


def normalize_terms(chunk: SourceChunk) -> list[dict]:
    phrase_rules = {
        "thermal rejection": ["heat rejection", "thermal rejection", "waste heat dissipation", "radiator bottleneck"],
        "plasma instability": ["plasma instability", "confinement instability"],
        "heat load": ["heat load", "waste heat"],
    }
    text = chunk.cleaned_text.lower()
    results = []
    for canonical, aliases in phrase_rules.items():
        found = [a for a in aliases if a in text]
        if found:
            results.append({
                "normalized_term": canonical,
                "aliases": sorted(set(found)),
                "confidence": 0.55 if len(found) == 1 else 0.78,
                "status": "proposed" if len(found) == 1 else "suggested",
            })
    noun_phrases = re.findall(r"\b[a-z]{4,}\s+[a-z]{4,}\b", text)
    for np in noun_phrases[:4]:
        cleaned = re.sub(r"\b(the|and|with|from|into|for)\b", "", np).strip()
        if cleaned and len(cleaned) > 5:
            results.append({"normalized_term": cleaned, "aliases": [np], "confidence": 0.45, "status": "proposed"})
    dedup = {}
    for r in results:
        dedup[r["normalized_term"]] = r
    return list(dedup.values())[:8]


def _find_candidate_node(db: Session, workspace_id: int, term: str) -> int | None:
    nodes = db.query(Node).filter(Node.workspace_id == workspace_id).all()
    term_set = set(term.split())
    best_id = None
    best_overlap = 0
    for n in nodes:
        nt = set((n.title + " " + n.summary).lower().split())
        overlap = len(term_set.intersection(nt))
        if overlap > best_overlap:
            best_overlap = overlap
            best_id = n.id
    return best_id if best_overlap > 0 else None


def propose_links(db: Session, workspace_id: int, source: Source, chunk: SourceChunk, claims: list[ExtractedItem], domain_tags: list[tuple[str, float]]) -> list[LinkProposal]:
    nodes = db.query(Node).filter(Node.workspace_id == workspace_id).all()
    proposals = []
    if not nodes:
        return proposals
    root = nodes[0]
    for claim in claims[:3]:
        base = 0.45
        if claim.kind in ["supports", "implies"]:
            edge_t = "supports"
            base += 0.12
        elif claim.kind == "contradicts":
            edge_t = "contradicts"
            base += 0.09
        elif claim.kind == "constrains":
            edge_t = "weakens"
            base += 0.1
        else:
            edge_t = "related_to"
        confidence = min(0.92, base + max([d[1] for d in domain_tags]))
        p = LinkProposal(
            workspace_id=workspace_id,
            source_id=source.id,
            source_node_id=root.id,
            target_node_id=root.id,
            proposed_edge_type=edge_t,
            rationale=f"Chunk claim ({claim.kind}) mapped to root concept from chunk {chunk.stable_chunk_id}",
            confidence=confidence,
            status="proposed" if confidence < 0.75 else "approved",
            metadata_json=json.dumps({"chunk_id": chunk.id, "claim": claim.text[:120]}),
        )
        db.add(p)
        db.flush()
        add_provenance(
            db,
            workspace_id=workspace_id,
            entity_type="link_proposal",
            entity_id=p.id,
            source_id=source.id,
            source_chunk_id=chunk.id,
            source_section_id=chunk.section_id,
            source_span=f"{claim.start}:{claim.end}",
            extraction_stage="link_proposal",
            extraction_method="rule_link_mapper",
            confidence=p.confidence,
        )
        proposals.append(p)
    return proposals


def persist_extraction_outputs(db: Session, source: Source, chunks: list[SourceChunk]) -> PipelineOutput:
    claims_count = eq_count = assumptions_count = domains_count = norm_count = merge_count = link_count = 0
    concept_nodes = db.query(Node).filter(Node.workspace_id == source.workspace_id, Node.type.in_(["concept", "constraint", "theory", "material", "energy"])) .all()

    for chunk in chunks:
        claims = extract_claims(chunk)
        equations = extract_equations(chunk)
        assumptions = extract_assumptions(chunk)
        domains = tag_domains(chunk)
        normalized = normalize_terms(chunk)

        for c in claims:
            node_id = concept_nodes[0].id if concept_nodes else None
            claim = Claim(
                workspace_id=source.workspace_id,
                node_id=node_id,
                source_chunk_id=chunk.id,
                statement=c.text,
                claim_type=c.kind if c.kind in ["supports", "contradicted", "constrains", "implies"] else "supported",
                confidence=c.confidence,
                evidence_strength=0.62,
                implications_json=json.dumps([f"relationship:{c.kind}"]),
                supporting_source_ids_json=json.dumps([source.id]),
            )
            db.add(claim)
            db.flush()
            add_provenance(
                db,
                workspace_id=source.workspace_id,
                entity_type="claim",
                entity_id=claim.id,
                source_id=source.id,
                source_chunk_id=chunk.id,
                source_section_id=chunk.section_id,
                source_span=f"{c.start}:{c.end}",
                extraction_stage="claim_extraction",
                extraction_method="sentence_rule_classifier",
                confidence=c.confidence,
                authored_mode="rule_extracted",
            )
            claims_count += 1

        for e in equations:
            base_layer = concept_nodes[0].layer_id if concept_nodes else None
            eq_node = Node(
                workspace_id=source.workspace_id,
                layer_id=base_layer,
                type="equation",
                title=f"Equation: {e.text[:28]}",
                summary=e.text,
                status="weakly_supported",
                confidence=e.confidence,
                metadata_json=json.dumps({"source_id": source.id, "chunk_id": chunk.id}),
            )
            db.add(eq_node)
            db.flush()
            db.add(Equation(node_id=eq_node.id, plain_text=e.text, latex="", variables_json="[]", assumptions_json="[]", notes="chunk extracted"))
            add_provenance(
                db,
                workspace_id=source.workspace_id,
                entity_type="equation",
                entity_id=eq_node.id,
                source_id=source.id,
                source_chunk_id=chunk.id,
                source_section_id=chunk.section_id,
                source_span=f"{e.start}:{e.end}",
                extraction_stage="equation_extraction",
                extraction_method="regex_equation_detector",
                confidence=e.confidence,
                authored_mode="rule_extracted",
            )
            eq_count += 1

        for a in assumptions:
            row = ExtractedAssumption(
                workspace_id=source.workspace_id,
                source_id=source.id,
                source_chunk_id=chunk.id,
                statement=a.text,
                confidence=a.confidence,
                status="unreviewed",
            )
            db.add(row)
            db.flush()
            add_provenance(
                db,
                workspace_id=source.workspace_id,
                entity_type="assumption",
                entity_id=row.id,
                source_id=source.id,
                source_chunk_id=chunk.id,
                source_section_id=chunk.section_id,
                source_span=f"{a.start}:{a.end}",
                extraction_stage="assumption_extraction",
                extraction_method="assumption_phrase_detector",
                confidence=a.confidence,
                authored_mode="rule_extracted",
            )
            assumptions_count += 1

        for d, conf in domains:
            tag = ChunkDomainTag(workspace_id=source.workspace_id, source_id=source.id, source_chunk_id=chunk.id, domain=d, confidence=conf)
            db.add(tag)
            db.flush()
            add_provenance(
                db,
                workspace_id=source.workspace_id,
                entity_type="domain_tag",
                entity_id=tag.id,
                source_id=source.id,
                source_chunk_id=chunk.id,
                source_section_id=chunk.section_id,
                extraction_stage="domain_tagging",
                extraction_method="keyword_domain_tagger",
                confidence=conf,
            )
            domains_count += 1

        for n in normalized:
            cand_node = _find_candidate_node(db, source.workspace_id, n["normalized_term"])
            term = NormalizedTerm(
                workspace_id=source.workspace_id,
                source_id=source.id,
                source_chunk_id=chunk.id,
                normalized_term=n["normalized_term"],
                aliases_json=json.dumps(n["aliases"]),
                confidence=n["confidence"],
                normalization_method="canonical_alias_rules",
                candidate_node_id=cand_node,
                status="proposed" if n["confidence"] < 0.75 else "suggested",
            )
            db.add(term)
            db.flush()
            add_provenance(
                db,
                workspace_id=source.workspace_id,
                entity_type="normalized_term",
                entity_id=term.id,
                source_id=source.id,
                source_chunk_id=chunk.id,
                source_section_id=chunk.section_id,
                extraction_stage="normalization",
                extraction_method="rule_alias_cluster",
                confidence=term.confidence,
            )
            norm_count += 1
            if cand_node and term.confidence < 0.8:
                mp = MergeProposal(
                    workspace_id=source.workspace_id,
                    left_node_id=cand_node,
                    right_node_id=cand_node,
                    rationale=f"Candidate duplicate around normalized term '{term.normalized_term}'",
                    confidence=term.confidence,
                    status="proposed",
                )
                db.add(mp)
                db.flush()
                merge_count += 1

        link_props = propose_links(db, source.workspace_id, source, chunk, claims, domains)
        link_count += len(link_props)

    db.commit()
    return PipelineOutput(
        source_id=source.id,
        sections_created=len({c.section_id for c in chunks if c.section_id is not None}),
        chunks_created=len(chunks),
        claims_created=claims_count,
        equations_created=eq_count,
        assumptions_created=assumptions_count,
        domains_created=domains_count,
        normalized_terms_created=norm_count,
        merge_proposals_created=merge_count,
        link_proposals_created=link_count,
    )


def run_extraction_pipeline(db: Session, source: Source, content_override: str = "") -> PipelineOutput:
    source.parse_status = "running"
    source.extraction_status = "running"
    raw = ingest_source_content(source, content_override)
    cleaned = clean_source_text(raw, source.content_format)
    source.raw_content = raw
    source.cleaned_text = cleaned
    source.parse_status = "parsed"

    db.query(SourceSection).filter(SourceSection.source_id == source.id).delete()
    db.query(SourceChunk).filter(SourceChunk.source_id == source.id).delete()
    db.query(ChunkDomainTag).filter(ChunkDomainTag.source_id == source.id).delete()
    db.query(ExtractedAssumption).filter(ExtractedAssumption.source_id == source.id).delete()
    db.commit()

    _, chunks = segment_document(db, source, cleaned)
    output = persist_extraction_outputs(db, source, chunks)
    source.extraction_status = "completed"
    db.commit()
    return output


def review_link_proposal(db: Session, proposal_id: int, decision: str, review_notes: str = "", edited_edge_type: str | None = None):
    proposal = db.get(LinkProposal, proposal_id)
    if not proposal:
        return None
    proposal.status = decision
    proposal.review_notes = review_notes
    if edited_edge_type:
        proposal.proposed_edge_type = edited_edge_type
    if decision == "approved":
        db.add(Edge(
            workspace_id=proposal.workspace_id,
            source_node_id=proposal.source_node_id,
            target_node_id=proposal.target_node_id,
            type=proposal.proposed_edge_type,
            label="reviewed_link",
            weight=proposal.confidence,
            metadata_json=json.dumps({"proposal_id": proposal.id, "reviewed": True}),
        ))
    add_provenance(
        db,
        workspace_id=proposal.workspace_id,
        entity_type="link_proposal_review",
        entity_id=proposal.id,
        source_id=proposal.source_id,
        extraction_stage="review",
        extraction_method="human_review",
        confidence=proposal.confidence,
        review_state=decision,
        human_reviewed=True,
        authored_mode="user_authored",
    )
    db.commit()
    db.refresh(proposal)
    return proposal


def review_merge_proposal(db: Session, proposal_id: int, decision: str, review_notes: str = ""):
    proposal = db.get(MergeProposal, proposal_id)
    if not proposal:
        return None
    proposal.status = decision
    proposal.review_notes = review_notes
    add_provenance(
        db,
        workspace_id=proposal.workspace_id,
        entity_type="merge_proposal_review",
        entity_id=proposal.id,
        extraction_stage="review",
        extraction_method="human_review",
        confidence=proposal.confidence,
        review_state=decision,
        human_reviewed=True,
        authored_mode="user_authored",
    )
    db.commit()
    db.refresh(proposal)
    return proposal
