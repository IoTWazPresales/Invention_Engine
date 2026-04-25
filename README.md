# DISCOVERY OS (Memory Palace Discovery Platform)

Local-first MVP for structured discovery and invention workflows.

## What this MVP includes

- FastAPI backend with SQLite domain model for workspaces, layers, nodes, edges, equations, sources, claims, blockers, breakthroughs, hypotheses, experiments, simulations, agents, runs, artifacts, and decisions.
- Seeded layer scaffold in exact required order for each new workspace.
- Discovery engine services for blocker analysis, breakthrough mapping, cross-domain bridge suggestions, research program generation, and transparent plausibility decomposition.
- Source ingestion + extraction endpoint that creates structured claims and uncertain candidate links.
- Agent orchestration with extensible provider adapter interface and mock adapters (openai/anthropic/xai) returning structured output.
- Next.js frontend with premium dark UI:
  - Dashboard `/`
  - Workspace `/workspace/[id]` with Graph / 3D / Analysis modes
  - Settings `/settings`
  - Agents `/agents`
  - About `/about`
- React Flow 2D graph canvas with typed node styling and interaction.
- react-three-fiber memory palace "knowledge solar system" view (root sphere + layered orbital node layout).
- Analysis mode surfacing blockers, breakthroughs, bridges, program priorities, and plausibility breakdown.
- Phase 2 trust features:
  - modular source extraction pipeline stages,
  - provenance records for extracted/generated entities,
  - uncertain link proposal review workflow,
  - benchmark seeding + evaluation harness and reports.
- Phase 3A ingestion features:
  - real ingestion paths (pasted text, uploaded txt/md/html/pdf),
  - HTML readability extraction + PDF text extraction,
  - section/chunk persistence with stable chunk ids,
  - chunk-level claims/equations/assumptions/domain-tags,
  - term normalization + merge proposals (reviewable),
  - richer source-span provenance.

## Repo structure

```text
apps/
  api/
  web/
packages/
  types/
  graph-core/
  discovery-engine/
  agent-runtime/
  memory-palace/
  ui/
docs/
  architecture/
  product/
```

## Local setup

### 1) API (default 8010)

```bash
cd apps/api
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --port 8010 --reload
```

Windows PowerShell equivalent:

```powershell
cd apps\api
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python -m uvicorn app.main:app --port 8010 --reload
```

Optional seed workspace (run after API starts):

```bash
DISCOVERY_API_BASE=http://127.0.0.1:8010 python seed.py
DISCOVERY_API_BASE=http://127.0.0.1:8010 python seed_benchmarks.py
```

### 2) Web (default 3010)

```bash
cd /workspace/Invention_Engine
npm install
npm run web:dev
```

Windows PowerShell equivalent:

```powershell
cd C:\Invention_Engine-work
npm install
npm run web:dev
```

Web app: `http://localhost:3010`
API docs: `http://127.0.0.1:8010/docs`

### 3) One-command dev runner with auto-port fallback

```bash
npm run dev
```

This uses `scripts/dev_runner.py` and resolves ports like:
- API default `8010`, fallback `8011`, `8012`, ...
- Web default `3010`, fallback `3011`, `3012`, ...

Environment overrides are supported:
- `DISCOVERY_API_PORT`
- `DISCOVERY_WEB_PORT`

## Seed behavior

The seed script creates a workspace with:
- root concept
- seeded theory/equation nodes and edges
- source + extraction
- blockers and prerequisite breakthroughs via analysis endpoints
- plausibility decomposition ready for inspection

## What is intentionally stubbed for MVP

- LLM providers are deterministic mocks through adapter interfaces.
- Source extraction uses deterministic heuristics, not full parser/NER pipelines.
- Advanced graph optimization and minimum-cut breakthrough set search are lightweight first-pass heuristics.
- No auth/multi-user or collaboration in MVP.

## Next steps to reach provider-backed intelligence

1. Replace mock provider adapters with real API-backed adapters + retry/rate limiting.
2. Add robust source parsers (PDF/HTML), equation parsing, and citation provenance tracking.
3. Promote reasoning services into dedicated graph-core package with weighted traversal + bottleneck optimization.
4. Add temporal plausibility history table for longitudinal delta tracking.
5. Add review workflows for uncertain links and contradiction adjudication.


## Evaluation workflow (Phase 2)

1. Seed benchmark workspaces:
   - `POST /benchmarks/seed`
2. For each benchmark workspace:
   - run `/sources/{id}/extract`
   - run blocker/dependency/hypothesis analysis endpoints
   - run `POST /workspaces/{id}/evaluate`
3. Read reports via `GET /workspaces/{id}/evaluation-reports`.

Scoring compares benchmark expectations vs observed outputs for:
- extracted claims
- blockers
- breakthroughs
- contradictions
- bridge concepts
- plausibility direction

## Map-Reality-first workflow (retrieval + extraction + reporting)

1. Create/open a workspace.
2. Run retrieval plan: `POST /workspaces/{id}/retrieval/plan`.
3. Run retrieval session: `POST /workspaces/{id}/retrieval/run`.
4. Ingest/extract sources (`/sources/ingest` or `/sources/upload`, then `/sources/{id}/extract`).
5. Generate current-state report: `POST /workspaces/{id}/current-state-reports`.
6. Review next actions in current-state report.
7. Then generate research brief / attempt solution mode.

## Phase 3A extraction workflow

1. `POST /sources/ingest` (text/url/html) or `POST /sources/upload` (txt/md/html/pdf).
2. `POST /sources/{id}/extract` runs staged pipeline: acquisition -> cleanup -> segmentation -> extraction -> normalization -> link proposals -> provenance persistence.
3. Inspect outputs via:
   - `GET /sources/{id}/sections`
   - `GET /sources/{id}/chunks`
   - `GET /sources/{id}/assumptions`
   - `GET /sources/{id}/domain-tags`
   - `GET /sources/{id}/normalized-terms`
   - `GET /workspaces/{workspace_id}/link-proposals`
   - `GET /workspaces/{workspace_id}/merge-proposals`
   - `GET /workspaces/{workspace_id}/provenance`
4. Review flows:
   - `POST /link-proposals/{id}/review`
   - `POST /merge-proposals/{id}/review`

Uncertain normalization and merge candidates remain review-first (not auto-merged).

## Troubleshooting

- `TypeError: Failed to fetch` in web UI typically means the API is not reachable from the browser.
  - Confirm API is running at `http://127.0.0.1:8010/docs`.
  - Confirm web app is running at `http://localhost:3010`.
  - If you use a non-default API host/port, set `NEXT_PUBLIC_API_BASE` before starting web:
    - PowerShell: `$env:NEXT_PUBLIC_API_BASE = "http://127.0.0.1:8010"`
    - Bash: `export NEXT_PUBLIC_API_BASE=http://127.0.0.1:8010`
- If install fails on Python 3.14 while building `pydantic-core`, use Python 3.12/3.13 for this MVP.

## Tests and verification commands

```bash
# backend tests
npm run test:api

# backend import/build check
cd apps/api && source .venv/bin/activate && python -m compileall app

# frontend build check
npm run web:build

# scripted e2e path:
# create workspace -> retrieval plan -> retrieval run -> ingest -> extract
# -> current-state report -> research brief
npm run verify:e2e
```

## Phase 3B research brief workflow

1. Ensure workspace has extracted evidence (`/sources/{id}/extract`).
2. Generate brief: `POST /workspaces/{workspace_id}/research-briefs` (optional `target_node_id`).
3. List briefs: `GET /workspaces/{workspace_id}/research-briefs`.
4. View full brief: `GET /research-briefs/{brief_id}`.
5. Optional refresh: `POST /research-briefs/{brief_id}/refresh`.

Brief sections are source-grounded and include trace references (claim ids, source ids, chunk ids).
