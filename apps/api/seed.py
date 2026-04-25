import os

import requests

BASE = os.getenv("DISCOVERY_API_BASE", "http://127.0.0.1:8010")

ws = requests.post(f"{BASE}/workspaces", json={
    "title": "Room-Temperature Superconducting Grid Interface",
    "description": "Investigate conditions for a plausible high-impact superconducting interface.",
    "root_question": "What must become true for practical room-temperature superconducting grid modules?",
    "objective": "Move from blocked to testable through dependency mapping.",
}).json()
wid = ws["id"]

nodes = requests.get(f"{BASE}/workspaces/{wid}/nodes").json()
root = nodes[0]

src1 = requests.post(f"{BASE}/sources", json={
    "workspace_id": wid,
    "title": "Hydride superconductivity under pressure",
    "authors": "A. Example et al.",
    "citation": "Example Journal 2025",
    "notes": "Pressure-dependent but informative for mechanism search",
    "source_type": "paper_summary",
    "publication_year": 2025,
}).json()
requests.post(f"{BASE}/sources/{src1['id']}/extract")

requests.post(f"{BASE}/workspaces/{wid}/analysis/blockers", params={"target_node_id": root["id"]})
requests.get(f"{BASE}/workspaces/{wid}/analysis/dependencies")
requests.get(f"{BASE}/workspaces/{wid}/analysis/plausibility")
plan = requests.post(f"{BASE}/workspaces/{wid}/retrieval/plan", json={"root_concept": ws["title"], "objective": ws["objective"]}).json()
requests.post(f"{BASE}/workspaces/{wid}/retrieval/run", json={"session_id": plan["id"], "max_candidates_per_query": 2})
requests.post(f"{BASE}/workspaces/{wid}/current-state-reports", json={"target_node_id": root["id"]})
requests.post(f"{BASE}/workspaces/{wid}/research-briefs", json={"target_node_id": root["id"]})

print(f"Seeded workspace {wid}")
