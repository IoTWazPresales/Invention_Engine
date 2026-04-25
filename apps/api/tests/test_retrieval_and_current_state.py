import json

from fastapi.testclient import TestClient

from app.main import app
from app.services.retrieval_engine import ADAPTERS


def _create_workspace(client: TestClient, title: str = "Fusion Energy") -> int:
    ws = client.post(
        "/workspaces",
        json={
            "title": title,
            "description": "retrieval proof test",
            "root_question": "Can compact fusion become practical?",
            "objective": "Map reality before solutions",
        },
    )
    assert ws.status_code == 200
    return ws.json()["id"]


def _plan_and_run(client: TestClient, workspace_id: int, max_candidates: int = 2) -> int:
    plan = client.post(
        f"/workspaces/{workspace_id}/retrieval/plan",
        json={"root_concept": "Fusion Energy", "objective": "Find blockers and prerequisites"},
    )
    assert plan.status_code == 200
    session_id = plan.json()["id"]
    run = client.post(
        f"/workspaces/{workspace_id}/retrieval/run",
        json={"session_id": session_id, "max_candidates_per_query": max_candidates},
    )
    assert run.status_code == 200
    return session_id


def test_arxiv_adapter_normalization_and_search(monkeypatch):
    adapter = ADAPTERS["arxiv"]

    def fake_get(*args, **kwargs):
        class Resp:
            status_code = 200
            text = """<?xml version='1.0' encoding='UTF-8'?>
            <feed xmlns='http://www.w3.org/2005/Atom'>
              <entry>
                <id>http://arxiv.org/abs/2401.12345v1</id>
                <published>2024-01-20T00:00:00Z</published>
                <title>Fusion Energy Systems Overview</title>
                <summary>Plasma confinement and thermal rejection constraints.</summary>
                <author><name>Alice Smith</name></author>
                <author><name>Bob Lee</name></author>
                <category term='physics.plasm-ph'/>
              </entry>
            </feed>
            """

            def raise_for_status(self):
                return None

        return Resp()

    monkeypatch.setattr("app.services.retrieval_engine.requests.get", fake_get)

    rows = adapter.search("Fusion Energy", limit=1)
    assert len(rows) == 1
    norm = adapter.normalize_result(rows[0])
    assert norm["source_class"] == "scholarly_article"
    assert norm["url"].startswith("http://arxiv.org/abs/")
    assert norm["pdf_url"].endswith(".pdf")
    assert "Fusion Energy" in norm["title"]
    fetch = adapter.fetch(norm)
    assert "summary" in fetch["metadata"]
    assert fetch["content"]


def test_retrieval_acceptance_extraction_and_current_state_trace(monkeypatch):
    with TestClient(app) as client:
        workspace_id = _create_workspace(client)

        def fake_search(query: str, limit: int = 5, filters: dict | None = None):
            return [
                {
                    "title": "Fusion Energy Heat Rejection Bottlenecks",
                    "summary": "Evidence demonstrates plasma confinement supports sustained output. Thermal rejection limits compact fusion systems. Assume ideal radiator behavior.",
                    "id_url": "https://arxiv.org/abs/2401.12345",
                    "published": "2024-01-20T00:00:00Z",
                    "authors": ["A. Smith"],
                    "categories": ["physics.plasm-ph"],
                }
            ]

        monkeypatch.setattr(ADAPTERS["arxiv"], "search", fake_search)

        session_id = _plan_and_run(client, workspace_id)
        candidates = client.get(f"/retrieval-sessions/{session_id}/candidates")
        assert candidates.status_code == 200
        candidate_rows = candidates.json()
        assert len(candidate_rows) >= 1

        class FakePdfPage:
            def __init__(self, text: str):
                self._text = text

            def extract_text(self):
                return self._text

        class FakePdfReader:
            def __init__(self, *_args, **_kwargs):
                self.pages = [
                    FakePdfPage("INTRODUCTION\n" + ("Fusion plasma confinement demonstrates scaling. " * 80)),
                    FakePdfPage("METHODS\n" + ("Equation Q = m*c*dt supports thermal analysis. " * 70)),
                ]

        class PdfResp:
            headers = {"Content-Type": "application/pdf"}
            content = b"%PDF-mock%"

            def raise_for_status(self):
                return None

        monkeypatch.setattr("app.services.retrieval_engine.PdfReader", FakePdfReader)
        monkeypatch.setattr("app.services.retrieval_engine.requests.get", lambda *args, **kwargs: PdfResp())

        accepted = client.post(
            f"/retrieval-candidates/{candidate_rows[0]['id']}/accept",
            json={"auto_extract": True},
        )
        assert accepted.status_code == 200
        accepted_json = accepted.json()
        assert accepted_json["status"] == "accepted"
        source_id = accepted_json["source"]["id"]
        assert accepted_json["source"]["raw_content"]
        source_meta = json.loads(accepted_json["source"]["ingestion_metadata_json"])
        assert source_meta["acquisition_level"] == "pdf_text"
        assert source_meta["content_length"] >= 1800

        accepted_again = client.post(
            f"/retrieval-candidates/{candidate_rows[0]['id']}/accept",
            json={"auto_extract": True},
        )
        assert accepted_again.status_code == 200
        assert accepted_again.json()["source"]["id"] == source_id

        reject = client.post(
            f"/retrieval-candidates/{candidate_rows[-1]['id']}/reject",
            json={"reason": "not relevant"},
        )
        assert reject.status_code == 200
        assert reject.json()["status"] == "rejected"

        source_chunks = client.get(f"/sources/{source_id}/chunks")
        assert source_chunks.status_code == 200
        assert len(source_chunks.json()) >= 1

        claims = client.get(f"/workspaces/{workspace_id}/claims")
        assert claims.status_code == 200
        claim_rows = claims.json()
        assert any(str(source_id) in (c.get("supporting_source_ids_json") or "") for c in claim_rows)

        report = client.post(
            f"/workspaces/{workspace_id}/current-state-reports",
            json={"target_node_id": None, "options": {"mode": "map_reality"}},
        )
        assert report.status_code == 200
        report_json = report.json()["report"]
        assert report_json["evidence_map"]["supporting_claims"]
        assert report_json["evidence_map"]["traceable_evidence_paths"]
        assert report_json["trace"]["source_depth_summary"]
        assert any(item.get("acquisition_level") == "pdf_text" for item in report_json["trace"]["source_depth_summary"])

        provenance = client.get(f"/workspaces/{workspace_id}/provenance")
        assert provenance.status_code == 200
        provenance_rows = provenance.json()
        assert any(
            p["entity_type"] == "retrieved_source_candidate"
            and p["extraction_stage"] == "retrieval_candidate_acceptance"
            for p in provenance_rows
        )
        assert any(p["entity_type"] == "source" and p["extraction_stage"] == "source_acquisition" for p in provenance_rows)
        assert any(p["entity_type"] == "claim" and p["source_id"] == source_id for p in provenance_rows)
        assert any(p["entity_type"] == "current_state_report" for p in provenance_rows)


def test_retrieval_failure_paths(monkeypatch):
    with TestClient(app) as client:
        workspace_id = _create_workspace(client, title="Fusion Failure Modes")
        session_id = _plan_and_run(client, workspace_id)

        # empty search result
        monkeypatch.setattr(ADAPTERS["arxiv"], "search", lambda *args, **kwargs: [])
        rerun = client.post(
            f"/workspaces/{workspace_id}/retrieval/run",
            json={"session_id": session_id, "max_candidates_per_query": 1},
        )
        assert rerun.status_code == 200

        session = client.get(f"/retrieval-sessions/{session_id}")
        assert session.status_code == 200
        assert any(q["status"] in {"no_results", "failed", "executed"} for q in session.json()["queries"])

        # malformed/network failure
        def boom(*args, **kwargs):
            raise RuntimeError("network unavailable")

        monkeypatch.setattr(ADAPTERS["arxiv"], "search", boom)
        rerun2 = client.post(
            f"/workspaces/{workspace_id}/retrieval/run",
            json={"session_id": session_id, "max_candidates_per_query": 1},
        )
        assert rerun2.status_code == 200

        session2 = client.get(f"/retrieval-sessions/{session_id}")
        assert session2.status_code == 200
        assert any("adapter_error" in (q["rationale"] or "") for q in session2.json()["queries"])


def test_accept_candidate_handles_extraction_failure(monkeypatch):
    with TestClient(app) as client:
        workspace_id = _create_workspace(client, title="Fusion Extraction Failure")

        monkeypatch.setattr(
            ADAPTERS["arxiv"],
            "search",
            lambda *args, **kwargs: [
                {
                    "title": "Fusion candidate extraction failure case",
                    "summary": "Assume a constrained fusion system.",
                    "id_url": "https://arxiv.org/abs/2402.00001",
                    "published": "2024-02-01T00:00:00Z",
                    "authors": ["A. Tester"],
                    "categories": ["physics.plasm-ph"],
                }
            ],
        )
        session_id = _plan_and_run(client, workspace_id, max_candidates=1)
        candidates = client.get(f"/retrieval-sessions/{session_id}/candidates").json()
        assert candidates

        def extraction_boom(*args, **kwargs):
            raise RuntimeError("forced extraction failure")

        monkeypatch.setattr("app.services.retrieval_engine.run_extraction_pipeline", extraction_boom)
        accepted = client.post(f"/retrieval-candidates/{candidates[0]['id']}/accept", json={"auto_extract": True})
        assert accepted.status_code == 200
        source = accepted.json()["source"]
        assert source["extraction_status"] == "failed"
        metadata = json.loads(source["ingestion_metadata_json"])
        assert "forced extraction failure" in metadata.get("extraction_error", "")


def test_pdf_fallback_to_abstract_for_low_quality_pdf(monkeypatch):
    with TestClient(app) as client:
        workspace_id = _create_workspace(client, title="Fusion Low PDF Quality")
        monkeypatch.setattr(
            ADAPTERS["arxiv"],
            "search",
            lambda *args, **kwargs: [
                {
                    "title": "Fusion low quality pdf",
                    "summary": "Abstract fallback should still provide extraction text.",
                    "id_url": "https://arxiv.org/abs/2403.00001",
                    "published": "2024-03-01T00:00:00Z",
                    "authors": ["A. LowPdf"],
                    "categories": ["physics.plasm-ph"],
                }
            ],
        )

        class TinyPdfReader:
            def __init__(self, *_args, **_kwargs):
                self.pages = [type("P", (), {"extract_text": lambda self: "tiny"})()]

        class PdfResp:
            headers = {"Content-Type": "application/pdf"}
            content = b"%PDF-tiny%"

            def raise_for_status(self):
                return None

        monkeypatch.setattr("app.services.retrieval_engine.PdfReader", TinyPdfReader)
        monkeypatch.setattr("app.services.retrieval_engine.requests.get", lambda *args, **kwargs: PdfResp())

        session_id = _plan_and_run(client, workspace_id, max_candidates=1)
        candidates = client.get(f"/retrieval-sessions/{session_id}/candidates").json()
        accepted = client.post(f"/retrieval-candidates/{candidates[0]['id']}/accept", json={"auto_extract": False})
        assert accepted.status_code == 200
        meta = json.loads(accepted.json()["source"]["ingestion_metadata_json"])
        assert meta["acquisition_level"] == "abstract_only"
        assert "pdf_text_too_short" in (meta.get("acquisition_error") or "")
