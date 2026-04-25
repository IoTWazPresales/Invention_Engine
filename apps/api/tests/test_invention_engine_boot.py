from fastapi.testclient import TestClient

from app.main import app


def test_engine_start_creates_workspace_and_autolaunches(monkeypatch):
    from app.services import retrieval_engine

    def fake_search(*args, **kwargs):
        return [
            {
                "title": "Fusion Reactor Constraint Survey",
                "summary": "Heat rejection limits compact reactors. We observe neutron damage constraints.",
                "id_url": "https://arxiv.org/abs/2401.00001",
                "published": "2024-01-01T00:00:00Z",
                "authors": ["A. Smith"],
                "categories": ["physics.plasm-ph"],
            }
        ]

    monkeypatch.setattr(retrieval_engine.ADAPTERS["arxiv"], "search", fake_search)

    with TestClient(app) as client:
        started = client.post(
            "/engine/start",
            json={"invention_target": "Fusion Energy Reactor", "objective": "Map blockers"},
        )
        assert started.status_code == 200
        payload = started.json()
        assert payload["workspace_id"]
        assert payload["retrieval_session_id"]
        assert payload["activity"]

        ws_id = payload["workspace_id"]
        ws = client.get(f"/workspaces/{ws_id}")
        assert ws.status_code == 200
        assert ws.json()["title"] == "Fusion Energy Reactor"

        nodes = client.get(f"/workspaces/{ws_id}/nodes").json()
        assert any(n["type"] == "concept" and n["title"] == "Fusion Energy Reactor" for n in nodes)
        assert any(n["type"] == "domain" for n in nodes)

        activity = client.get(f"/workspaces/{ws_id}/engine/activity")
        assert activity.status_code == 200
        assert len(activity.json()["activity"]) >= 3



def test_provider_settings_and_council_orchestration_path():
    with TestClient(app) as client:
        ws = client.post(
            "/workspaces",
            json={"title": "Robotics Actuator", "root_question": "What constraints dominate?", "objective": "Map first"},
        )
        ws_id = ws.json()["id"]

        settings = client.get("/providers/settings")
        assert settings.status_code == 200
        assert "providers" in settings.json()

        patch = client.post(
            "/providers/settings",
            json={"provider": "openai", "enabled": True, "model": "gpt-4.1-mini", "api_key": "dummy"},
        )
        assert patch.status_code == 200

        council = client.post(
            f"/workspaces/{ws_id}/agent-council/run",
            json={"prompt": "Map grounded blockers and challenge assumptions.", "mode": "grounded"},
        )
        assert council.status_code == 200
        body = council.json()
        assert body["independent"]
        assert "collaboration" in body
        assert "challenge" in body
        assert "synthesis" in body



def test_engine_start_exposes_visible_failure_diagnostics(monkeypatch):
    from app.services import retrieval_engine

    def boom(*args, **kwargs):
        raise RuntimeError("arxiv unavailable")

    monkeypatch.setattr(retrieval_engine.ADAPTERS["arxiv"], "search", boom)

    with TestClient(app) as client:
        started = client.post(
            "/engine/start",
            json={"invention_target": "Flying Car Without Fans", "objective": "Map constraints"},
        )
        assert started.status_code == 200
        out = started.json()
        assert out.get("activity")
        assert any("failed" in a.get("status", "") for a in out.get("activity", []))
