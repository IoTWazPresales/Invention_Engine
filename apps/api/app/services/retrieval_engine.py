import json
import re
import urllib.parse
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import datetime
from io import BytesIO

import requests
from pypdf import PdfReader
from sqlalchemy.orm import Session

from app.models.models import (
    CoverageGap,
    RetrievalQuery,
    RetrievalSession,
    RetrievedSourceCandidate,
    SearchExpansionDecision,
    Source,
    Workspace,
)
from app.services.extraction_pipeline import run_extraction_pipeline
from app.services.provenance import add_provenance


ARXIV_ATOM_NS = {"atom": "http://www.w3.org/2005/Atom"}


LANES = [
    "direct_concept",
    "fundamentals_background",
    "blockers_constraints",
    "contradictions",
    "prerequisite_domains",
    "theory_mechanisms",
    "equations_models",
    "experiments_simulations",
    "engineering_implementation",
    "analogous_systems",
]


@dataclass
class RetrievalRunResult:
    session_id: int
    candidates_created: int
    gaps_identified: int
    expansions_created: int
    status: str
    adapter: str


class RetrievalAdapter:
    name: str

    def search(self, query: str, limit: int = 5, filters: dict | None = None) -> list[dict]:
        raise NotImplementedError

    def fetch(self, candidate: dict) -> dict:
        raise NotImplementedError

    def normalize_result(self, result: dict) -> dict:
        raise NotImplementedError


class ArxivAdapter(RetrievalAdapter):
    name = "arxiv"

    def search(self, query: str, limit: int = 5, filters: dict | None = None) -> list[dict]:
        encoded = urllib.parse.quote_plus(query)
        url = f"https://export.arxiv.org/api/query?search_query=all:{encoded}&start=0&max_results={limit}&sortBy=relevance&sortOrder=descending"
        response = requests.get(url, timeout=25, headers={"User-Agent": "InventionEngine/1.0 (retrieval-proof-pass)"})
        response.raise_for_status()
        root = ET.fromstring(response.text)
        results = []
        for entry in root.findall("atom:entry", ARXIV_ATOM_NS):
            title = (entry.findtext("atom:title", default="", namespaces=ARXIV_ATOM_NS) or "").strip()
            summary = (entry.findtext("atom:summary", default="", namespaces=ARXIV_ATOM_NS) or "").strip()
            id_url = (entry.findtext("atom:id", default="", namespaces=ARXIV_ATOM_NS) or "").strip()
            published = (entry.findtext("atom:published", default="", namespaces=ARXIV_ATOM_NS) or "").strip()
            authors = [a.findtext("atom:name", default="", namespaces=ARXIV_ATOM_NS) for a in entry.findall("atom:author", ARXIV_ATOM_NS)]
            categories = [c.attrib.get("term", "") for c in entry.findall("atom:category", ARXIV_ATOM_NS)]
            results.append(
                {
                    "title": title,
                    "summary": summary,
                    "id_url": id_url,
                    "published": published,
                    "authors": [a for a in authors if a],
                    "categories": [c for c in categories if c],
                }
            )
        return results

    def fetch(self, candidate: dict) -> dict:
        raw = candidate.get("raw", {}) if isinstance(candidate, dict) else {}
        summary = (
            candidate.get("summary")
            or raw.get("summary")
            or candidate.get("snippet")
            or ""
        )
        title = candidate.get("title") or raw.get("title") or ""
        url = candidate.get("url") or raw.get("id_url") or ""
        published = candidate.get("published") or raw.get("published") or ""
        authors = candidate.get("authors") or raw.get("authors") or []
        categories = candidate.get("categories") or raw.get("categories") or []
        return {
            "content": summary,
            "content_format": "text",
            "metadata": {
                "title": title,
                "url": url,
                "summary": summary[:3000],
                "authors": authors,
                "published": published,
                "categories": categories,
                "retrieval_adapter": self.name,
            },
        }

    def normalize_result(self, result: dict) -> dict:
        title = result.get("title", "").strip()
        summary = result.get("summary", "").strip()
        url = result.get("id_url", "").strip()
        arxiv_id = url.rstrip("/").split("/")[-1] if url else ""
        core_arxiv_id = arxiv_id.split("v")[0] if arxiv_id else ""
        pdf_url = f"https://arxiv.org/pdf/{core_arxiv_id}.pdf" if core_arxiv_id else ""
        return {
            "title": title,
            "url": url,
            "pdf_url": pdf_url,
            "snippet": summary[:500],
            "source_class": "scholarly_article",
            "external_id": arxiv_id,
            "authors": result.get("authors", []),
            "published": result.get("published", ""),
            "categories": result.get("categories", []),
            "raw": result,
        }


ADAPTERS: dict[str, RetrievalAdapter] = {
    "arxiv": ArxivAdapter(),
}
MIN_PDF_TEXT_CHARS = 1800


def _normalize_title(text: str) -> str:
    t = re.sub(r"[^a-z0-9 ]+", " ", (text or "").lower())
    return re.sub(r"\s{2,}", " ", t).strip()


def _title_similarity(a: str, b: str) -> float:
    sa = set(_normalize_title(a).split())
    sb = set(_normalize_title(b).split())
    if not sa or not sb:
        return 0.0
    return len(sa.intersection(sb)) / max(len(sa), len(sb))


def _score_candidate(normalized: dict, query: RetrievalQuery, existing_titles: list[str]) -> dict:
    title = normalized["title"]
    snippet = normalized.get("snippet", "")
    q_terms = set(_normalize_title(query.query_text).split())
    title_terms = set(_normalize_title(title).split())
    relevance = 0.35 + min(0.6, len(q_terms.intersection(title_terms)) * 0.08)
    credibility = 0.82
    evidence_density = 0.5 + min(0.35, len(snippet.split()) / 800)
    novelty = 0.6
    dup_score = max([_title_similarity(title, t) for t in existing_titles], default=0.0)
    domain_coverage = 0.5 + (0.2 if query.lane in {"prerequisite_domains", "analogous_systems"} else 0.0)
    foundational = 0.7 if query.lane in {"direct_concept", "fundamentals_background"} else 0.5
    published = normalized.get("published", "")
    recency = 0.5
    if published:
        try:
            year = int(published[:4])
            recency = max(0.2, min(0.9, (year - 2000) / 30))
        except Exception:
            recency = 0.5
    aggregate = (
        relevance * 0.25
        + credibility * 0.2
        + evidence_density * 0.14
        + novelty * 0.1
        + (1 - dup_score) * 0.12
        + domain_coverage * 0.1
        + foundational * 0.05
        + recency * 0.04
    )
    return {
        "relevance_score": round(relevance, 3),
        "credibility_score": round(credibility, 3),
        "evidence_density_score": round(evidence_density, 3),
        "novelty_score": round(novelty, 3),
        "duplication_overlap_score": round(dup_score, 3),
        "domain_coverage_score": round(domain_coverage, 3),
        "foundational_value_score": round(foundational, 3),
        "recency_score": round(recency, 3),
        "aggregate_score": round(aggregate, 3),
    }


def build_retrieval_plan(db: Session, workspace_id: int, root_concept: str | None, objective: str | None):
    ws = db.get(Workspace, workspace_id)
    if not ws:
        return None
    concept = (root_concept or ws.title or "Unknown concept").strip()
    objective_text = (objective or ws.objective or ws.root_question or "").strip()
    plan = {
        "root_concept": concept,
        "objective": objective_text,
        "adapter": "arxiv",
        "lanes": LANES,
        "queries": [
            {"lane": "direct_concept", "query": f"{concept}"},
            {"lane": "fundamentals_background", "query": f"{concept} fundamentals theory"},
            {"lane": "blockers_constraints", "query": f"{concept} limitations constraints bottlenecks"},
            {"lane": "prerequisite_domains", "query": f"{concept} enabling technologies materials"},
            {"lane": "experiments_simulations", "query": f"{concept} experiment simulation"},
        ],
    }
    session = RetrievalSession(
        workspace_id=workspace_id,
        root_concept=concept,
        objective=objective_text,
        status="planned",
        plan_json=json.dumps(plan),
        coverage_summary_json=json.dumps({"lanes_total": len(LANES), "covered": 0, "adapter": "arxiv"}),
        marginal_value_score=1.0,
    )
    db.add(session)
    db.flush()
    for idx, q in enumerate(plan["queries"], start=1):
        db.add(
            RetrievalQuery(
                retrieval_session_id=session.id,
                workspace_id=workspace_id,
                lane=q["lane"],
                query_text=q["query"],
                priority=idx,
                status="planned",
                rationale=f"Map-reality retrieval lane {q['lane']}",
            )
        )
    db.commit()
    db.refresh(session)
    add_provenance(
        db,
        workspace_id,
        "retrieval_session",
        session.id,
        extraction_stage="retrieval_plan",
        extraction_method="arxiv_plan_builder",
        confidence=0.78,
        authored_mode="rule_extracted",
    )
    db.commit()
    return session


def run_retrieval(db: Session, workspace_id: int, session_id: int, max_candidates_per_query: int = 3):
    session = db.get(RetrievalSession, session_id)
    if not session or session.workspace_id != workspace_id:
        return None
    plan = json.loads(session.plan_json or "{}")
    adapter_name = plan.get("adapter", "arxiv")
    adapter = ADAPTERS.get(adapter_name)
    if not adapter:
        raise RuntimeError(f"Unknown retrieval adapter: {adapter_name}")

    queries = (
        db.query(RetrievalQuery)
        .filter(RetrievalQuery.retrieval_session_id == session_id)
        .order_by(RetrievalQuery.priority.asc())
        .all()
    )
    existing_sources = db.query(Source).filter(Source.workspace_id == workspace_id).all()
    existing_titles = [s.title for s in existing_sources]
    existing_urls = {s.url for s in existing_sources if s.url}
    created = 0
    covered_lanes: set[str] = set()
    for q in queries:
        q.status = "executed"
        try:
            raw_results = adapter.search(q.query_text, limit=max_candidates_per_query)
        except Exception as exc:
            q.status = "failed"
            q.rationale = f"{q.rationale} | adapter_error={exc}"
            continue
        if not raw_results:
            q.status = "no_results"
            q.rationale = f"{q.rationale} | adapter_empty_result_set=true"
            continue
        for raw in raw_results:
            normalized = adapter.normalize_result(raw)
            if normalized["url"] and normalized["url"] in existing_urls:
                continue
            if any(_title_similarity(normalized["title"], t) > 0.92 for t in existing_titles):
                continue
            scores = _score_candidate(normalized, q, existing_titles)
            candidate = RetrievedSourceCandidate(
                retrieval_session_id=session_id,
                retrieval_query_id=q.id,
                workspace_id=workspace_id,
                title=normalized["title"][:255],
                url=normalized["url"],
                source_class=normalized["source_class"],
                snippet=normalized["snippet"],
                status="candidate",
                metadata_json=json.dumps(
                    {
                        "adapter": adapter.name,
                        "external_id": normalized.get("external_id"),
                        "authors": normalized.get("authors", []),
                        "published": normalized.get("published"),
                        "categories": normalized.get("categories", []),
                        "raw": normalized.get("raw", {}),
                    }
                ),
                **scores,
            )
            db.add(candidate)
            db.flush()
            add_provenance(
                db,
                workspace_id,
                "retrieved_source_candidate",
                candidate.id,
                extraction_stage="retrieval_run",
                extraction_method=f"{adapter.name}_search",
                confidence=candidate.aggregate_score,
                authored_mode="rule_extracted",
            )
            created += 1
            covered_lanes.add(q.lane)
            existing_titles.append(candidate.title)
            if candidate.url:
                existing_urls.add(candidate.url)

    missing_lanes = [lane for lane in LANES if lane not in covered_lanes]
    gaps_created = 0
    for lane in missing_lanes[:3]:
        db.add(
            CoverageGap(
                retrieval_session_id=session.id,
                workspace_id=workspace_id,
                domain=lane,
                reason=f"No candidates returned for lane={lane}",
                severity=0.7,
                status="open",
            )
        )
        gaps_created += 1
    session.status = "completed"
    session.coverage_summary_json = json.dumps(
        {
            "adapter": adapter.name,
            "lanes_total": len(LANES),
            "covered": len(covered_lanes),
            "missing": len(missing_lanes),
            "candidates": created,
        }
    )
    session.marginal_value_score = max(0.15, 1 - (created / 100.0))
    db.commit()
    return RetrievalRunResult(
        session_id=session.id,
        candidates_created=created,
        gaps_identified=gaps_created,
        expansions_created=0,
        status=session.status,
        adapter=adapter.name,
    )


def _candidate_to_source(db: Session, candidate: RetrievedSourceCandidate, auto_extract: bool = True):
    if candidate.status == "accepted":
        meta = json.loads(candidate.metadata_json or "{}")
        existing_source_id = meta.get("ingested_source_id")
        if existing_source_id:
            existing = db.get(Source, existing_source_id)
            if existing:
                return existing

    # dedupe against existing source by url/title
    existing = db.query(Source).filter(Source.workspace_id == candidate.workspace_id, Source.url == candidate.url).first() if candidate.url else None
    if not existing:
        for s in db.query(Source).filter(Source.workspace_id == candidate.workspace_id).all():
            if _title_similarity(candidate.title, s.title) > 0.94:
                existing = s
                break
    if existing:
        candidate.status = "accepted"
        meta = json.loads(candidate.metadata_json or "{}")
        meta["ingested_source_id"] = existing.id
        meta["fetch_status"] = "deduped_existing"
        candidate.metadata_json = json.dumps(meta)
        db.commit()
        return existing

    plan_session = db.get(RetrievalSession, candidate.retrieval_session_id)
    adapter_name = json.loads(plan_session.plan_json or "{}").get("adapter", "arxiv") if plan_session else "arxiv"
    adapter = ADAPTERS.get(adapter_name, ADAPTERS["arxiv"])
    meta = json.loads(candidate.metadata_json or "{}")
    raw_payload = meta.get("raw", {}) if isinstance(meta.get("raw"), dict) else {}
    external_id = meta.get("external_id")
    pdf_url = raw_payload.get("pdf_url")
    if not pdf_url and external_id:
        core_id = str(external_id).split("v")[0]
        if core_id:
            pdf_url = f"https://arxiv.org/pdf/{core_id}.pdf"

    acquisition_status = "pending"
    acquisition_level = "metadata_only"
    acquisition_error = ""
    acquisition_method = "arxiv_metadata_fallback"
    extraction_quality_hint = "low"
    fetched_content_type = "text/plain"
    acquired_content = ""

    if pdf_url:
        try:
            pdf_response = requests.get(
                pdf_url,
                timeout=35,
                headers={"User-Agent": "InventionEngine/1.0 (retrieval-proof-pass)"},
            )
            pdf_response.raise_for_status()
            fetched_content_type = pdf_response.headers.get("Content-Type", fetched_content_type)
            reader = PdfReader(BytesIO(pdf_response.content))
            extracted_pages = []
            seen_prefixes: set[str] = set()
            for idx, page in enumerate(reader.pages):
                page_text = (page.extract_text() or "").strip()
                if not page_text:
                    continue
                prefix = page_text[:220]
                if prefix in seen_prefixes:
                    continue
                seen_prefixes.add(prefix)
                extracted_pages.append(f"\n# Page {idx + 1}\n{page_text}")
            parsed_pdf_text = "\n".join(extracted_pages).strip()
            if len(parsed_pdf_text) >= MIN_PDF_TEXT_CHARS:
                acquired_content = parsed_pdf_text
                acquisition_level = "pdf_text"
                acquisition_status = "completed"
                acquisition_method = "arxiv_pdf_parse"
                extraction_quality_hint = "high"
            else:
                acquisition_error = f"pdf_text_too_short:{len(parsed_pdf_text)}"
                acquisition_status = "fallback"
        except Exception as exc:
            acquisition_error = f"pdf_fetch_or_parse_failed:{exc}"
            acquisition_status = "fallback"
    else:
        acquisition_status = "fallback"
        acquisition_error = "pdf_url_missing"

    fetch_payload = adapter.fetch(
        {
            "title": candidate.title,
            "url": candidate.url,
            "snippet": candidate.snippet,
            **meta,
        }
    )
    summary_text = (fetch_payload.get("content", "") or "").strip()
    if not acquired_content and summary_text:
        acquired_content = summary_text
        acquisition_level = "abstract_only"
        acquisition_status = "completed_fallback"
        acquisition_method = "arxiv_abstract_fallback"
        extraction_quality_hint = "medium"
    if not acquired_content:
        acquired_content = " ".join(
            [
                candidate.title or "",
                candidate.snippet or "",
                " ".join(fetch_payload.get("metadata", {}).get("authors", []) or []),
            ]
        ).strip()
        acquisition_level = "metadata_only"
        acquisition_status = "completed_fallback"
        if not acquisition_error:
            acquisition_error = "abstract_missing_fell_back_to_metadata"
        extraction_quality_hint = "low"
        acquisition_method = "arxiv_metadata_fallback"
    raw_content = acquired_content[:250000]

    source = Source(
        workspace_id=candidate.workspace_id,
        title=candidate.title,
        url=candidate.url or "",
        notes=candidate.snippet,
        source_type="retrieved_scholarly",
        authors=", ".join(fetch_payload.get("metadata", {}).get("authors", [])),
        raw_content=raw_content,
        cleaned_text="",
        content_format="pdf_text" if acquisition_level == "pdf_text" else fetch_payload.get("content_format", "text"),
        parse_status="pending",
        extraction_status="pending",
        ingestion_metadata_json=json.dumps(
            {
                "retrieval_session_id": candidate.retrieval_session_id,
                "retrieval_query_id": candidate.retrieval_query_id,
                "candidate_id": candidate.id,
                "adapter": adapter.name,
                "accepted_at": datetime.utcnow().isoformat(),
                "acquisition_level": acquisition_level,
                "acquisition_status": acquisition_status,
                "acquisition_method": acquisition_method,
                "acquisition_error": acquisition_error,
                "content_length": len(raw_content),
                "extraction_quality_hint": extraction_quality_hint,
                "source_url": candidate.url or fetch_payload.get("metadata", {}).get("url", ""),
                "pdf_url": pdf_url or "",
                "fetched_content_type": fetched_content_type,
                "external_id": external_id,
                **fetch_payload.get("metadata", {}),
            }
        ),
    )
    db.add(source)
    db.flush()
    add_provenance(
        db,
        source.workspace_id,
        "source",
        source.id,
        source_id=source.id,
        source_ids=[source.id],
        extraction_stage="retrieval_candidate_acceptance",
        extraction_method=f"{adapter.name}_fetch",
        confidence=candidate.aggregate_score,
        authored_mode="rule_extracted",
    )
    add_provenance(
        db,
        source.workspace_id,
        "source",
        source.id,
        source_id=source.id,
        source_ids=[source.id],
        extraction_stage="source_acquisition",
        extraction_method=acquisition_method,
        confidence=0.9 if acquisition_level == "pdf_text" else 0.75,
        authored_mode="rule_extracted",
    )
    add_provenance(
        db,
        source.workspace_id,
        "retrieved_source_candidate",
        candidate.id,
        source_id=source.id,
        source_ids=[source.id],
        extraction_stage="retrieval_candidate_acceptance",
        extraction_method=f"{adapter.name}_candidate_accept",
        confidence=candidate.aggregate_score,
        authored_mode="rule_extracted",
    )
    candidate.status = "accepted"
    meta["ingested_source_id"] = source.id
    meta["fetch_status"] = "fetched"
    candidate.metadata_json = json.dumps(meta)
    db.commit()

    if auto_extract:
        try:
            run_extraction_pipeline(db, source)
        except Exception as exc:
            source.extraction_status = "failed"
            ingestion_meta = json.loads(source.ingestion_metadata_json or "{}")
            ingestion_meta["extraction_error"] = str(exc)
            source.ingestion_metadata_json = json.dumps(ingestion_meta)
            db.commit()
    return source


def accept_retrieval_candidate(db: Session, candidate_id: int, auto_extract: bool = True):
    candidate = db.get(RetrievedSourceCandidate, candidate_id)
    if not candidate:
        return None
    source = _candidate_to_source(db, candidate, auto_extract=auto_extract)
    return candidate, source


def reject_retrieval_candidate(db: Session, candidate_id: int, reason: str = ""):
    candidate = db.get(RetrievedSourceCandidate, candidate_id)
    if not candidate:
        return None
    meta = json.loads(candidate.metadata_json or "{}")
    meta["rejection_reason"] = reason
    meta["rejected_at"] = datetime.utcnow().isoformat()
    candidate.metadata_json = json.dumps(meta)
    candidate.status = "rejected"
    add_provenance(
        db,
        candidate.workspace_id,
        "retrieved_source_candidate",
        candidate.id,
        extraction_stage="retrieval_candidate_rejection",
        extraction_method="manual_rejection",
        confidence=0.95,
        authored_mode="user_authored",
    )
    db.commit()
    return candidate


def expand_retrieval(db: Session, workspace_id: int, session_id: int, domains: list[str], rationale: str):
    session = db.get(RetrievalSession, session_id)
    if not session or session.workspace_id != workspace_id:
        return None
    additions = []
    for domain in domains:
        query_text = f"{session.root_concept} {domain} technical paper"
        q = RetrievalQuery(
            retrieval_session_id=session_id,
            workspace_id=workspace_id,
            lane="prerequisite_domains",
            query_text=query_text,
            priority=50,
            status="planned",
            rationale=f"Expansion for coverage gap domain={domain}",
        )
        db.add(q)
        db.flush()
        additions.append(query_text)
    decision = SearchExpansionDecision(
        retrieval_session_id=session_id,
        workspace_id=workspace_id,
        decision="expand",
        rationale=rationale,
        new_queries_json=json.dumps(additions),
    )
    db.add(decision)
    db.commit()
    return decision
