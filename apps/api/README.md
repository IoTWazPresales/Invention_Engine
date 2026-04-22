# Discovery OS API

## Run

```bash
cd apps/api
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload
```

## Phase 3A ingestion quickstart

1. Ingest source text:
```bash
curl -X POST http://127.0.0.1:8000/sources/ingest \
  -H 'content-type: application/json' \
  -d '{"workspace_id":1,"title":"Sample Source","content":"Thermal rejection limit constrains performance. Assume ideal cooling. Q = m*c*dt.","content_format":"text","source_type":"pasted_text"}'
```

2. Run extraction:
```bash
curl -X POST http://127.0.0.1:8000/sources/1/extract
```

3. Inspect chunked + extracted outputs:
```bash
curl http://127.0.0.1:8000/sources/1/chunks
curl http://127.0.0.1:8000/sources/1/assumptions
curl http://127.0.0.1:8000/sources/1/domain-tags
curl http://127.0.0.1:8000/sources/1/normalized-terms
curl http://127.0.0.1:8000/workspaces/1/provenance
```

## Benchmark suite

```bash
DISCOVERY_API_BASE=http://127.0.0.1:8000 python seed_benchmarks.py
```


## Research brief generation

```bash
curl -X POST http://127.0.0.1:8000/workspaces/1/research-briefs \
  -H "content-type: application/json" \
  -d "{\"target_node_id\": null}"

curl http://127.0.0.1:8000/workspaces/1/research-briefs
curl http://127.0.0.1:8000/research-briefs/1
```
