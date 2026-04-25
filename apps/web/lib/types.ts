export type Workspace = { id: number; title: string; description: string; root_question: string }
export type Layer = { id: number; title: string; key: string; order: number }
export type Node = { id: number; workspace_id: number; layer_id: number | null; type: string; title: string; summary: string; x: number; y: number; status: string }
export type Edge = { id: number; source_node_id: number; target_node_id: number; type: string; label: string }
export type Source = { id: number; title: string; source_type: string; parse_status: string; extraction_status: string; content_format: string; raw_content?: string; ingestion_metadata_json?: string }
export type SourceChunk = { id: number; stable_chunk_id: string; section_title: string; ordinal: number; text: string; token_estimate: number }
