import json

from fastapi.testclient import TestClient

from app.main import app
from app.services.extraction_pipeline import clean_source_text, classify_relationships, section_detection


def _create_workspace(client: TestClient, title: str) -> int:
    resp = client.post(
        "/workspaces",
        json={
            "title": title,
            "description": "scientific extraction test",
            "root_question": "How does this behave?",
            "objective": "Map scientific constraints",
        },
    )
    assert resp.status_code == 200
    return resp.json()["id"]


def test_pdf_cleanup_reduces_repeated_noise_and_sections_detectable():
    raw = "\n".join(
        [
            "Journal Header 2026",
            "Page 1",
            "ABSTRACT",
            "We observe improved confinement.",
            "Journal Header 2026",
            "Page 2",
            "METHODS",
            "Assume ideal MHD.",
            "RESULTS",
            "Heat rejection limits compact reactor scaling.",
            "REFERENCES",
            "[1] noise",
        ]
    )
    cleaned = clean_source_text(raw, "pdf_text")
    assert cleaned.count("Journal Header 2026") <= 1
    assert "REFERENCES" not in cleaned.upper()
    sections = section_detection(cleaned)
    titles = [s[0].lower() for s in sections]
    assert any("method" in t for t in titles)
    assert any("result" in t for t in titles)


def test_scientific_extraction_persists_section_and_chunk_quality_hints():
    with TestClient(app) as client:
        wid = _create_workspace(client, "Fusion Energy Reactor")
        source = client.post(
            "/sources/ingest",
            json={
                "workspace_id": wid,
                "title": "Fusion paper",
                "content": """
ABSTRACT
We observe confinement gains and results show improved stability.

METHODS
Assume idealized transport and approximate steady-state profile.
P_fusion = n^2 * <sigma v> * E.

RESULTS
Heat rejection limits deployment and neutron damage constrains wall lifetime.
Thus material degradation implies maintenance bottlenecks.
""",
                "source_type": "pasted_text",
                "content_format": "text",
            },
        )
        assert source.status_code == 200
        sid = source.json()["id"]
        ex = client.post(f"/sources/{sid}/extract")
        assert ex.status_code == 200

        sections = client.get(f"/sources/{sid}/sections").json()
        chunks = client.get(f"/sources/{sid}/chunks").json()
        assert sections
        assert chunks
        assert any("section_label" in json.loads(s.get("metadata_json") or "{}") for s in sections)
        assert any("signal_score" in json.loads(c.get("metadata_json") or "{}") for c in chunks)


def test_constraint_assumption_result_and_classification_rules():
    assert classify_relationships("This bottleneck limits reactor operation.") == "constrains"
    assert classify_relationships("We observe improved gain in experiments.") == "observation"
    assert classify_relationships("The model implies thermal instability.") == "implies"



def test_linking_kernel_generates_equation_and_non_self_merge_links():
    with TestClient(app) as client:
        wid = _create_workspace(client, "Fusion Linking")
        source = client.post(
            "/sources/ingest",
            json={
                "workspace_id": wid,
                "title": "Fusion linking paper",
                "content": """
INTRODUCTION
Thermal rejection and waste heat dissipation are key constraints.

METHODS
Q = m*c*dt. Q = m*c*dt + losses.
Assume ideal plasma confinement.

RESULTS
Confinement instability constrains efficiency and evidence supports coolant redesign.
""",
                "source_type": "pasted_text",
                "content_format": "text",
            },
        )
        sid = source.json()["id"]
        ex = client.post(f"/sources/{sid}/extract")
        assert ex.status_code == 200
        links = client.get(f"/workspaces/{wid}/link-proposals").json()
        merges = client.get(f"/workspaces/{wid}/merge-proposals").json()
        assert any(json.loads(l.get("metadata_json") or "{}").get("link_kind") in {"concept_to_equation", "equation_similarity"} for l in links)
        assert all(m["left_node_id"] != m["right_node_id"] for m in merges)



def test_current_state_uses_enriched_scientific_evidence_trace():
    with TestClient(app) as client:
        wid = _create_workspace(client, "Fusion State")
        src = client.post(
            "/sources/ingest",
            json={
                "workspace_id": wid,
                "title": "Fusion evidence",
                "content": "RESULTS\nWe observe high neutron damage limits material endurance. Therefore new alloys are required.",
                "source_type": "pasted_text",
                "content_format": "text",
            },
        ).json()
        client.post(f"/sources/{src['id']}/extract")
        report = client.post(
            f"/workspaces/{wid}/current-state-reports",
            json={"target_node_id": None, "options": {"mode": "map_reality"}},
        )
        assert report.status_code == 200
        body = report.json()["report"]
        assert "constraints" in body["evidence_map"]
        assert "results_observations" in body["evidence_map"]
