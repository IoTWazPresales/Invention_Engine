import os
import requests

BASE = os.getenv("DISCOVERY_API_BASE", "http://127.0.0.1:8000")

seed = requests.post(f"{BASE}/benchmarks/seed", params={"reset_existing": True})
seed.raise_for_status()
workspace_ids = seed.json()["workspace_ids"]

for wid in workspace_ids:
    nodes = requests.get(f"{BASE}/workspaces/{wid}/nodes").json()
    root = next((n for n in nodes if n["type"] == "concept"), None)

    sources = requests.get(f"{BASE}/workspaces/{wid}/sources").json()
    for s in sources:
        requests.post(f"{BASE}/sources/{s['id']}/extract").raise_for_status()

    if root:
        requests.post(f"{BASE}/workspaces/{wid}/analysis/blockers", params={"target_node_id": root["id"]}).raise_for_status()
        requests.get(f"{BASE}/workspaces/{wid}/analysis/dependencies").raise_for_status()
        blockers = requests.get(f"{BASE}/workspaces/{wid}/blockers").json()
        if blockers:
            requests.post(f"{BASE}/workspaces/{wid}/analysis/hypotheses", params={"blocker_id": blockers[0]["id"]}).raise_for_status()

    report = requests.post(f"{BASE}/workspaces/{wid}/evaluate").json()
    print(f"Workspace {wid} score={report['overall_score']}")

print("Benchmark seed + evaluation complete")
