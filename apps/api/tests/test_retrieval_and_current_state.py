from fastapi.testclient import TestClient

from app.main import app


def test_retrieval_current_state_and_brief_flow():
    with TestClient(app) as client:
        ws = client.post(
            "/workspaces",
            json={
                "title": "Fusion Energy",
                "description": "retrieval test",
                "root_question": "Can compact fusion become practical?",
                "objective": "Map reality before solutions",
            },
        )
        assert ws.status_code == 200
        workspace_id = ws.json()["id"]

        plan = client.post(
            f"/workspaces/{workspace_id}/retrieval/plan",
            json={"root_concept": "Fusion Energy", "objective": "Find blockers and prerequisites"},
        )
        assert plan.status_code == 200
        session_id = plan.json()["id"]

        run = client.post(
            f"/workspaces/{workspace_id}/retrieval/run",
            json={"session_id": session_id, "max_candidates_per_query": 2},
        )
        assert run.status_code == 200
        assert run.json()["candidates_created"] > 0

        candidates = client.get(f"/retrieval-sessions/{session_id}/candidates")
        assert candidates.status_code == 200
        assert len(candidates.json()) > 0

        source = client.post(
            "/sources/ingest",
            json={
                "workspace_id": workspace_id,
                "title": "Fusion heat note",
                "content": "Thermal rejection limits compact fusion. Assume ideal radiator. Q = m*c*dt.",
                "source_type": "pasted_text",
                "content_format": "text",
            },
        )
        assert source.status_code == 200
        source_id = source.json()["id"]

        extracted = client.post(f"/sources/{source_id}/extract")
        assert extracted.status_code == 200
        assert extracted.json()["claims_created"] >= 1

        report = client.post(
            f"/workspaces/{workspace_id}/current-state-reports",
            json={"target_node_id": None, "options": {"mode": "map_reality"}},
        )
        assert report.status_code == 200
        assert "report" in report.json()

        brief = client.post(
            f"/workspaces/{workspace_id}/research-briefs",
            json={"target_node_id": None, "options": {"mode": "attempt_solutions"}},
        )
        assert brief.status_code == 200
