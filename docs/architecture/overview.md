# Discovery OS Architecture

- Canonical graph entities live in SQLite via FastAPI.
- Discovery engine services expose blocker/dependency/bridge/program/plausibility analysis.
- Agent runtime uses provider adapter interfaces with deterministic mock providers.
- Next.js UI renders graph, analysis, and 3D memory-palace views backed by API state.
