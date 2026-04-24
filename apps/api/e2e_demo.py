import json
import os
import requests


BASE = os.getenv("DISCOVERY_API_BASE", "http://127.0.0.1:8010")


def post(path, payload):
    r = requests.post(f"{BASE}{path}", json=payload, timeout=120)
    r.raise_for_status()
    return r.json()


def get(path):
    r = requests.get(f"{BASE}{path}", timeout=120)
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
    retrieval_run = post(f"/workspaces/{wid}/retrieval/run", {"session_id": session_id, "max_candidates_per_query": 2})
    candidates = get(f"/retrieval-sessions/{session_id}/candidates")
    if not candidates:
        raise RuntimeError("No retrieval candidates were returned from arXiv.")
    accepted = post(f"/retrieval-candidates/{candidates[0]['id']}/accept", {"auto_extract": True})
    source = accepted["source"]
    source_meta = json.loads(source.get("ingestion_metadata_json") or "{}")

    report = post(f"/workspaces/{wid}/current-state-reports", {"target_node_id": None, "options": {"mode": "map_reality"}})
    claims = get(f"/workspaces/{wid}/claims")
    chunks = get(f"/sources/{source['id']}/chunks")
    sections = get(f"/sources/{source['id']}/sections")
    links = get(f"/workspaces/{wid}/link-proposals")
    nodes = get(f"/workspaces/{wid}/nodes")
    provenance = get(f"/workspaces/{wid}/provenance")
    trace_paths = report.get("report", {}).get("evidence_map", {}).get("traceable_evidence_paths", [])
    sample_path = trace_paths[0] if trace_paths else {}
    section_labels = {}
    for sec in sections:
        meta = json.loads(sec.get("metadata_json") or "{}")
        label = meta.get("section_label", "unknown")
        section_labels[label] = section_labels.get(label, 0) + 1
    constraint_count = sum(1 for c in claims if c.get("claim_type") in {"constraint", "constrains"})
    equation_nodes = [n for n in nodes if n.get("type") == "equation"]
    eq_link = next((l for l in links if json.loads(l.get("metadata_json") or "{}").get("link_kind") in {"concept_to_equation", "equation_similarity"}), None)

    print("workspace_id:", wid)
    print("retrieval_session_id:", session_id)
    print("retrieval_run:", retrieval_run)
    print("candidate_id:", candidates[0]["id"])
    print("candidate_title:", candidates[0]["title"])
    print("candidate_url:", candidates[0]["url"])
    print("accepted_source_id:", source["id"])
    print("accepted_source_title:", source["title"])
    print("accepted_source_content_chars:", len(source.get("raw_content", "")))
    print("acquisition_level:", source_meta.get("acquisition_level"))
    print("acquisition_status:", source_meta.get("acquisition_status"))
    print("acquisition_error:", source_meta.get("acquisition_error"))
    print("pdf_url:", source_meta.get("pdf_url"))
    print("content_length:", source_meta.get("content_length"))
    print("accepted_source_metadata:", source.get("ingestion_metadata_json"))
    print("chunk_count:", len(chunks))
    print("section_count:", len(sections))
    print("section_label_summary:", section_labels)
    print("claims_count:", len(claims))
    print("constraint_count:", constraint_count)
    print("equation_count:", len(equation_nodes))
    print("example_equation_link:", eq_link)
    print("provenance_count:", len(provenance))
    print("traceable_evidence_paths_count:", len(trace_paths))
    print("traceable_evidence_sample:", sample_path)
    print("current_state_report_id:", report["id"])
    print("retrieved_candidates:", len(candidates))


if __name__ == "__main__":
    main()
