import os
import requests


BASE = os.getenv("DISCOVERY_API_BASE", "http://127.0.0.1:8010")


def post(path, payload):
    r = requests.post(f"{BASE}{path}", json=payload, timeout=30)
    r.raise_for_status()
    return r.json()


def get(path):
    r = requests.get(f"{BASE}{path}", timeout=30)
    r.raise_for_status()
    return r.json()


def main():
    ws = post(
        "/workspaces",
        {
            "title": "Compact Fusion Propulsion",
            "description": "End-to-end demo",
            "root_question": "Can compact fusion propulsion become testable?",
            "objective": "Map reality first, then attempt solutions.",
        },
    )
    wid = ws["id"]
    plan = post(f"/workspaces/{wid}/retrieval/plan", {"root_concept": ws["title"], "objective": ws["objective"]})
    session_id = plan["id"]
    post(f"/workspaces/{wid}/retrieval/run", {"session_id": session_id, "max_candidates_per_query": 2})
    source = post(
        "/sources/ingest",
        {
            "workspace_id": wid,
            "title": "Thermal bottleneck summary",
            "content": "Thermal rejection bottleneck constrains compact reactors. Assume ideal radiator. Q = m*c*dt.",
            "source_type": "pasted_text",
            "content_format": "text",
        },
    )
    post(f"/sources/{source['id']}/extract", {})
    report = post(f"/workspaces/{wid}/current-state-reports", {"target_node_id": None, "options": {"mode": "map_reality"}})
    brief = post(f"/workspaces/{wid}/research-briefs", {"target_node_id": None, "options": {"mode": "attempt_solutions"}})
    print("workspace_id:", wid)
    print("retrieval_session_id:", session_id)
    print("current_state_report_id:", report["id"])
    print("research_brief_id:", brief["id"])
    print("retrieved_candidates:", len(get(f"/retrieval-sessions/{session_id}/candidates")))


if __name__ == "__main__":
    main()
