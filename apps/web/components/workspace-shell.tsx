'use client'

import { useQuery } from '@tanstack/react-query'
import { Canvas } from '@react-three/fiber'
import { OrbitControls, Text } from '@react-three/drei'
import ReactFlow, { Background, Controls, MarkerType, addEdge, applyEdgeChanges, applyNodeChanges } from 'reactflow'
import 'reactflow/dist/style.css'
import { ChangeEvent, useEffect, useMemo, useState } from 'react'
import { apiGet, apiPost, apiPostForm } from '@/lib/api'
import { Edge, Layer, Node, Source, SourceChunk } from '@/lib/types'

type Mode = 'graph' | 'three' | 'analysis' | 'retrieval' | 'current_state'

const inspectorTabs = ['Overview','Claims','Equations','Sources','Blockers','Breakthroughs','Hypotheses','Experiments','Feasibility','Agent Findings','Dependency Chains']

export default function WorkspaceShell({ workspaceId }: { workspaceId: number }) {
  const [mode, setMode] = useState<Mode>('graph')
  const [selectedNode, setSelectedNode] = useState<Node | null>(null)
  const [selectedSourceId, setSelectedSourceId] = useState<number | null>(null)
  const [pasteTitle, setPasteTitle] = useState('')
  const [pasteText, setPasteText] = useState('')
  const [selectedBriefId, setSelectedBriefId] = useState<number | null>(null)
  const [selectedReportId, setSelectedReportId] = useState<number | null>(null)
  const [uiError, setUiError] = useState<string | null>(null)

  const nodesQ = useQuery({ queryKey: ['nodes', workspaceId], queryFn: () => apiGet<Node[]>(`/workspaces/${workspaceId}/nodes`) })
  const edgesQ = useQuery({ queryKey: ['edges', workspaceId], queryFn: () => apiGet<Edge[]>(`/workspaces/${workspaceId}/edges`) })
  const layersQ = useQuery({ queryKey: ['layers', workspaceId], queryFn: () => apiGet<Layer[]>(`/workspaces/${workspaceId}/layers`) })
  const sourcesQ = useQuery({ queryKey: ['sources', workspaceId], queryFn: () => apiGet<Source[]>(`/workspaces/${workspaceId}/sources`) })

  const sourceChunksQ = useQuery({
    queryKey: ['source-chunks', selectedSourceId],
    enabled: !!selectedSourceId,
    queryFn: () => apiGet<SourceChunk[]>(`/sources/${selectedSourceId}/chunks`),
  })
  const sourceClaimsQ = useQuery({
    queryKey: ['source-claims', workspaceId, selectedSourceId],
    enabled: !!selectedSourceId,
    queryFn: async () => {
      const claims = await apiGet<any[]>(`/workspaces/${workspaceId}/claims`)
      return claims.filter((c) => c.supporting_source_ids_json?.includes(String(selectedSourceId)))
    },
  })
  const assumptionsQ = useQuery({
    queryKey: ['source-assumptions', selectedSourceId],
    enabled: !!selectedSourceId,
    queryFn: () => apiGet<any[]>(`/sources/${selectedSourceId}/assumptions`),
  })
  const tagsQ = useQuery({
    queryKey: ['source-tags', selectedSourceId],
    enabled: !!selectedSourceId,
    queryFn: () => apiGet<any[]>(`/sources/${selectedSourceId}/domain-tags`),
  })
  const normalizedQ = useQuery({
    queryKey: ['source-normalized', selectedSourceId],
    enabled: !!selectedSourceId,
    queryFn: () => apiGet<any[]>(`/sources/${selectedSourceId}/normalized-terms`),
  })
  const linksQ = useQuery({ queryKey: ['links', workspaceId], queryFn: () => apiGet<any[]>(`/workspaces/${workspaceId}/link-proposals`) })
  const mergesQ = useQuery({ queryKey: ['merges', workspaceId], queryFn: () => apiGet<any[]>(`/workspaces/${workspaceId}/merge-proposals`) })

  const briefsQ = useQuery({ queryKey: ['briefs', workspaceId], queryFn: () => apiGet<any[]>(`/workspaces/${workspaceId}/research-briefs`) })
  const reportsQ = useQuery({ queryKey: ['current-state-reports', workspaceId], queryFn: () => apiGet<any[]>(`/workspaces/${workspaceId}/current-state-reports`) })
  const reportDetailQ = useQuery({
    queryKey: ['current-state-report-detail', selectedReportId],
    enabled: !!selectedReportId,
    queryFn: () => apiGet<any>(`/current-state-reports/${selectedReportId}`),
  })
  const briefDetailQ = useQuery({
    queryKey: ['brief-detail', selectedBriefId],
    enabled: !!selectedBriefId,
    queryFn: () => apiGet<any>(`/research-briefs/${selectedBriefId}`),
  })
  const provenanceQ = useQuery({ queryKey: ['prov', workspaceId, selectedSourceId], queryFn: async () => {
    const all = await apiGet<any[]>(`/workspaces/${workspaceId}/provenance`)
    return selectedSourceId ? all.filter((p)=>p.source_id===selectedSourceId) : all
  } })

  const analysisQ = useQuery({ queryKey: ['analysis', workspaceId, mode], queryFn: async () => ({
    blockers: await apiGet<any>(`/workspaces/${workspaceId}/analysis/blockers`),
    dependencies: await apiGet<any>(`/workspaces/${workspaceId}/analysis/dependencies`),
    plausibility: await apiGet<any>(`/workspaces/${workspaceId}/analysis/plausibility`),
    bridges: await apiGet<any>(`/workspaces/${workspaceId}/analysis/bridges`),
    program: await apiGet<any[]>(`/workspaces/${workspaceId}/analysis/program`),
  }) })
  const retrievalSessionsQ = useQuery({ queryKey: ['retrieval-sessions', workspaceId], queryFn: () => apiGet<any[]>(`/workspaces/${workspaceId}/retrieval/sessions`) })
  const engineActivityQ = useQuery({ queryKey: ['engine-activity', workspaceId], queryFn: () => apiGet<any>(`/workspaces/${workspaceId}/engine/activity`) })
  const [councilPrompt, setCouncilPrompt] = useState('Map grounded constraints and challenge weak assumptions.')
  const [councilResult, setCouncilResult] = useState<any>(null)

  const [rfNodes, setRfNodes] = useState<any[]>([])
  const [rfEdges, setRfEdges] = useState<any[]>([])

  const graphData = useMemo(() => {
    const n = (nodesQ.data ?? []).map((node) => ({
      id: String(node.id),
      position: { x: node.x ?? Math.random() * 400, y: node.y ?? Math.random() * 300 },
      data: { label: `${node.title} (${node.type})` },
      style: { background: colorByType(node.type), color: '#dbe9ff', border: '1px solid #1f2937', borderRadius: 8, padding: 8 },
    }))
    const e = (edgesQ.data ?? []).map((edge) => ({ id: String(edge.id), source: String(edge.source_node_id), target: String(edge.target_node_id), label: edge.type, markerEnd: { type: MarkerType.ArrowClosed } }))
    return { n, e }
  }, [nodesQ.data, edgesQ.data])

  useEffect(() => { setRfNodes(graphData.n); setRfEdges(graphData.e) }, [graphData])

  async function ingestPaste() {
    if (!pasteTitle || !pasteText) return
    try {
      setUiError(null)
      await apiPost('/sources/ingest', {
        workspace_id: workspaceId,
        title: pasteTitle,
        content: pasteText,
        source_type: 'pasted_text',
        content_format: 'text',
      })
      setPasteText('')
      sourcesQ.refetch()
    } catch (err) {
      setUiError(err instanceof Error ? err.message : 'Failed to ingest source text.')
    }
  }

  async function handleFileUpload(e: ChangeEvent<HTMLInputElement>) {
    const f = e.target.files?.[0]
    if (!f) return
    try {
      setUiError(null)
      const form = new FormData()
      form.append('workspace_id', String(workspaceId))
      form.append('title', f.name)
      form.append('source_type', 'uploaded_file')
      form.append('file', f)
      await apiPostForm('/sources/upload', form)
      sourcesQ.refetch()
    } catch (err) {
      setUiError(err instanceof Error ? err.message : 'Failed to upload source file.')
    } finally {
      e.target.value = ''
    }
  }

  return (
    <div className="h-screen p-3 flex flex-col gap-2">
      <div className="panel p-3 flex justify-between items-center">
        <div className="font-semibold">Workspace #{workspaceId}</div>
        <div className="flex gap-2">
          {(['graph','three','analysis','retrieval','current_state'] as Mode[]).map((m) => <button key={m} className={`px-3 py-1 rounded ${mode===m ? 'bg-cyan-700' : 'bg-zinc-900'}`} onClick={() => setMode(m)}>{m.toUpperCase()}</button>)}
          <button className="px-3 py-1 bg-zinc-900 rounded" onClick={async () => {
            try {
              setUiError(null)
              const plan = await apiPost<any>(`/workspaces/${workspaceId}/retrieval/plan`, { root_concept: selectedNode?.title ?? undefined, objective: nodesQ.data?.find((n)=>n.type==='concept')?.summary ?? undefined })
              await apiPost(`/workspaces/${workspaceId}/retrieval/run`, { session_id: plan.id, max_candidates_per_query: 2 })
              retrievalSessionsQ.refetch()
            } catch (err) {
              setUiError(err instanceof Error ? err.message : 'Failed retrieval run.')
            }
          }}>Run Retrieval</button>
          <button className="px-3 py-1 bg-zinc-900 rounded" onClick={async () => {
            try {
              setUiError(null)
              await apiPost(`/workspaces/${workspaceId}/current-state-reports`, { target_node_id: selectedNode?.id ?? null, options: { mode: 'map_reality' } })
              reportsQ.refetch()
            } catch (err) {
              setUiError(err instanceof Error ? err.message : 'Failed to generate current-state report.')
            }
          }}>Generate Current-State</button>
          <button className="px-3 py-1 bg-zinc-900 rounded" onClick={async () => {
            try {
              setUiError(null)
              const root = nodesQ.data?.find((n) => n.type === 'concept')
              if (root) await apiPost(`/workspaces/${workspaceId}/analysis/blockers?target_node_id=${root.id}`)
              nodesQ.refetch()
            } catch (err) {
              setUiError(err instanceof Error ? err.message : 'Failed to run blocker analysis.')
            }
          }}>Analyze Blockers</button>
          <button className="px-3 py-1 bg-zinc-900 rounded" onClick={async () => {
            try {
              setUiError(null)
              await apiPost(`/workspaces/${workspaceId}/research-briefs`, { target_node_id: selectedNode?.id ?? null })
              briefsQ.refetch()
            } catch (err) {
              setUiError(err instanceof Error ? err.message : 'Failed to generate research brief.')
            }
          }}>Generate Research Brief</button>
          <button className="px-3 py-1 bg-zinc-900 rounded" onClick={async () => {
            try {
              setUiError(null)
              const out = await apiPost<any>(`/workspaces/${workspaceId}/agent-council/run`, { prompt: councilPrompt, mode: 'grounded' })
              setCouncilResult(out)
            } catch (err) {
              setUiError(err instanceof Error ? err.message : 'Failed to run agent council.')
            }
          }}>Run Agent Council</button>
        </div>
      </div>
      {uiError && <div className="panel p-2 border border-red-700 text-red-200 text-xs">{uiError}</div>}
      <div className="flex-1 grid grid-cols-12 gap-2 min-h-0">
        <aside className="col-span-2 panel p-3 overflow-auto">
          <h3 className="font-medium mb-2">Layers</h3>
          {(layersQ.data ?? []).map((l) => <div key={l.id} className="text-sm text-zinc-300">{l.order}. {l.title}</div>)}
          <h3 className="font-medium mt-4 mb-2">Sources</h3>
          {(sourcesQ.data ?? []).map((s) => <button key={s.id} className={`block text-left text-xs py-1 w-full ${selectedSourceId===s.id?'text-cyan-300':''}`} onClick={() => setSelectedSourceId(s.id)}>{s.title}</button>)}
          <h3 className="font-medium mt-4 mb-2">Research Briefs</h3>
          {(briefsQ.data ?? []).slice(0,6).map((b:any) => <button key={b.id} className={`block text-left text-xs py-1 w-full ${selectedBriefId===b.id?'text-cyan-300':''}`} onClick={() => setSelectedBriefId(b.id)}>{b.title}</button>)}
          <h3 className="font-medium mt-4 mb-2">Current-State Reports</h3>
          {(reportsQ.data ?? []).slice(0,6).map((r:any) => <button key={r.id} className={`block text-left text-xs py-1 w-full ${selectedReportId===r.id?'text-cyan-300':''}`} onClick={() => setSelectedReportId(r.id)}>{r.title}</button>)}
          <h3 className="font-medium mt-4 mb-2">Retrieval Sessions</h3>
          {(retrievalSessionsQ.data ?? []).slice(0,6).map((s:any) => <div key={s.id} className="text-xs text-zinc-400">#{s.id} {s.status}</div>)}
          <h3 className="font-medium mt-4 mb-2">Engine Activity</h3>
          {(engineActivityQ.data?.activity ?? []).slice(-8).map((a:any,idx:number)=><div key={idx} className="text-[11px] text-zinc-400">[{a.status}] {a.detail}</div>)}
          <h3 className="font-medium mt-4 mb-2">Ingest</h3>
          <input className="w-full mb-1 text-xs bg-zinc-900 p-1" placeholder="Source title" value={pasteTitle} onChange={(e)=>setPasteTitle(e.target.value)} />
          <textarea className="w-full text-xs bg-zinc-900 p-1" rows={4} placeholder="Paste text..." value={pasteText} onChange={(e)=>setPasteText(e.target.value)} />
          <button className="mt-1 text-xs px-2 py-1 bg-zinc-800 rounded" onClick={ingestPaste}>Add Text Source</button>
          <input className="mt-2 text-xs" type="file" accept=".txt,.md,.markdown,.html,.htm,.pdf" onChange={handleFileUpload} />
          {selectedSourceId && <button className="mt-2 text-xs px-2 py-1 bg-zinc-800 rounded" onClick={async ()=>{
            try {
              setUiError(null)
              await apiPost(`/sources/${selectedSourceId}/extract`)
              sourceChunksQ.refetch(); sourceClaimsQ.refetch(); assumptionsQ.refetch(); tagsQ.refetch(); normalizedQ.refetch(); linksQ.refetch(); mergesQ.refetch(); provenanceQ.refetch(); nodesQ.refetch();
            } catch (err) {
              setUiError(err instanceof Error ? err.message : 'Failed to run source extraction.')
            }
          }}>Run Extraction</button>}
        </aside>
        <section className="col-span-7 panel overflow-hidden">
          {mode === 'graph' && <ReactFlow nodes={rfNodes} edges={rfEdges} onNodesChange={(c) => setRfNodes((nds) => applyNodeChanges(c, nds))} onEdgesChange={(c) => setRfEdges((eds) => applyEdgeChanges(c, eds))} onConnect={(params) => setRfEdges((eds) => addEdge(params, eds))} onNodeClick={(_, n) => setSelectedNode(nodesQ.data?.find((x)=>String(x.id)===n.id) ?? null)} fitView><Background /><Controls /></ReactFlow>}
          {mode === 'three' && <Canvas camera={{ position: [0, 14, 22], fov: 60 }}><color attach="background" args={['#020202']} /><ambientLight intensity={0.6} /><pointLight intensity={18} position={[0, 0, 0]} color="#33d3ff" /><mesh><sphereGeometry args={[1.3, 32, 32]} /><meshStandardMaterial emissive="#22b8ff" emissiveIntensity={1.5} color="#001820" /></mesh>{(nodesQ.data ?? []).map((n, i) => {const r = 3 + (n.layer_id ?? 1) * 0.75; const a = (i / Math.max(1, (nodesQ.data ?? []).length)) * Math.PI * 2; return <group key={n.id} position={[Math.cos(a) * r, ((i % 7) - 3) * 0.2, Math.sin(a) * r]} onClick={() => setSelectedNode(n)}><mesh><sphereGeometry args={[0.25, 16, 16]} /><meshStandardMaterial color={colorByType(n.type)} emissive={colorByType(n.type)} emissiveIntensity={0.25} /></mesh><Text position={[0, 0.35, 0]} fontSize={0.18} color="white">{n.title.slice(0, 18)}</Text></group>})}<OrbitControls enablePan={false} /></Canvas>}
          {mode === 'analysis' && <div className="p-4 grid grid-cols-2 gap-3 overflow-auto h-full">
            <div className="panel p-3"><h4 className="font-semibold">Top Blockers</h4>{analysisQ.data?.blockers?.items?.map((b:any) => <div key={b.id} className="text-sm">{b.title} ({b.severity})</div>)}</div>
            <div className="panel p-3"><h4 className="font-semibold">Prerequisite Breakthroughs</h4>{analysisQ.data?.dependencies?.items?.slice(0,6).map((d:any)=> <div key={d.id} className="text-sm">{d.title}</div>)}</div>
            <div className="panel p-3"><h4 className="font-semibold">Bridge Concepts</h4>{analysisQ.data?.bridges?.items?.map((b:any,idx:number)=><div key={idx} className="text-sm">{b.bridge} • {b.confidence}</div>)}</div>
            <div className="panel p-3"><h4 className="font-semibold">Research Program</h4>{analysisQ.data?.program?.map((p:any,idx:number)=><div key={idx} className="text-sm">P{p.priority}: {p.subproblem}</div>)}</div>
            <div className="panel p-3 col-span-2"><h4 className="font-semibold">Plausibility Breakdown</h4><pre className="text-xs text-cyan-100 whitespace-pre-wrap">{JSON.stringify(analysisQ.data?.plausibility, null, 2)}</pre></div>
            {councilResult && <div className="panel p-3 col-span-2"><h4 className="font-semibold">Agent Council Synthesis</h4><pre className="text-xs text-cyan-100 whitespace-pre-wrap">{JSON.stringify(councilResult.synthesis, null, 2)}</pre></div>}
          </div>}
          {mode === 'retrieval' && <div className="p-4 space-y-3 overflow-auto h-full">
            {(retrievalSessionsQ.data ?? []).slice(0,8).map((s:any) => <div key={s.id} className="panel p-3">
              <div className="font-semibold">Session #{s.id} • {s.status}</div>
              <div className="text-xs text-zinc-400">{s.root_concept}</div>
              <pre className="text-xs mt-2 whitespace-pre-wrap">{JSON.stringify(JSON.parse(s.coverage_summary_json || '{}'), null, 2)}</pre>
            </div>)}
          </div>}
          {mode === 'current_state' && <div className="p-4 space-y-3 overflow-auto h-full">
            {reportDetailQ.data ? <>
              <div className="panel p-3">
                <div className="font-semibold">{reportDetailQ.data.title}</div>
                <div className="text-xs text-zinc-400">Plausibility: {reportDetailQ.data.overall_plausibility}</div>
                <div className="text-sm mt-2">{reportDetailQ.data.summary}</div>
              </div>
              <div className="panel p-3">
                <h4 className="font-semibold">Next Actions</h4>
                {(reportDetailQ.data.report?.next_actions ?? []).map((a:any, idx:number) => <div key={idx} className="text-sm mt-1">{a.action}: {a.reason}</div>)}
              </div>
            </> : <div className="text-sm text-zinc-500">Generate and select a current-state report.</div>}
          </div>}
        </section>
        <aside className="col-span-3 panel p-3 overflow-auto">
          <h3 className="font-medium mb-2">Inspector</h3>
          <div className="flex flex-wrap gap-1 mb-3">{inspectorTabs.map((t) => <span key={t} className="text-[10px] px-2 py-1 rounded bg-zinc-900">{t}</span>)}</div>
          {selectedReportId && reportDetailQ.data ? <div className="space-y-2 text-xs">
            <div className="font-semibold">{reportDetailQ.data.title}</div>
            <div className="text-zinc-400">Current-State Plausibility: {reportDetailQ.data.overall_plausibility}</div>
            <details open><summary className="cursor-pointer">Open Questions</summary>{(reportDetailQ.data.report?.open_questions ?? []).map((q:string, idx:number)=> <div key={idx} className="mt-1 p-1 bg-zinc-900 rounded">{q}</div>)}</details>
            <details><summary className="cursor-pointer">Domain Map</summary>{(reportDetailQ.data.report?.domain_map ?? []).slice(0,10).map((d:any, idx:number)=> <div key={idx} className="mt-1 p-1 bg-zinc-900 rounded">{d.branch}: {d.count}</div>)}</details>
          </div> : selectedBriefId && briefDetailQ.data ? <div className="space-y-2 text-xs">
            <div className="font-semibold">{briefDetailQ.data.title}</div>
            <div className="text-zinc-400">Plausibility: {briefDetailQ.data.overall_plausibility}</div>
            <pre className="text-[11px] bg-zinc-900 p-2 rounded whitespace-pre-wrap">{briefDetailQ.data.brief?.sections?.executive_summary?.text}</pre>
            <details><summary className="cursor-pointer">Evidence Support</summary>{(briefDetailQ.data.brief?.sections?.evidence_support?.items ?? []).slice(0,5).map((i:any)=> <div key={i.claim_id} className="mt-1 p-1 bg-zinc-900 rounded">#{i.claim_id} {i.statement}</div>)}</details>
            <details><summary className="cursor-pointer">Contradictions / Constraints</summary>{(briefDetailQ.data.brief?.sections?.contradictions_constraints?.items ?? []).slice(0,5).map((i:any)=> <div key={i.claim_id} className="mt-1 p-1 bg-zinc-900 rounded">{i.type}: {i.statement}</div>)}</details>
            <details><summary className="cursor-pointer">Source Trace</summary>{(briefDetailQ.data.brief?.sections?.source_evidence_trace?.provenance_samples ?? []).slice(0,6).map((p:any)=> <div key={p.id} className="mt-1 p-1 bg-zinc-900 rounded">{p.entity_type} #{p.entity_id} src:{p.source_id} chunk:{p.source_chunk_id} span:{p.source_span}</div>)}</details>
          </div> : selectedSourceId ? <div className="space-y-2 text-xs">
            <textarea className="w-full text-xs bg-zinc-900 p-1 rounded" rows={2} value={councilPrompt} onChange={(e)=>setCouncilPrompt(e.target.value)} />
            <div className="font-semibold">Source #{selectedSourceId}</div>
            {(() => {
              const src = (sourcesQ.data ?? []).find((s)=>s.id===selectedSourceId) as any
              const meta = src?.ingestion_metadata_json ? JSON.parse(src.ingestion_metadata_json) : {}
              return <div className="space-y-1 text-zinc-300">
                <div>Acquisition: {meta.acquisition_level ?? 'unknown'} ({meta.acquisition_status ?? 'n/a'})</div>
                <div>Content length: {meta.content_length ?? (src?.raw_content?.length ?? 0)}</div>
                {meta.acquisition_error ? <div className="text-amber-300">Acquisition error: {meta.acquisition_error}</div> : null}
              </div>
            })()}
            <div>Chunks: {sourceChunksQ.data?.length ?? 0}</div>
            <div>Claims: {sourceClaimsQ.data?.length ?? 0}</div>
            <div>Assumptions: {assumptionsQ.data?.length ?? 0}</div>
            <div>Domain tags: {tagsQ.data?.length ?? 0}</div>
            <div>Normalization suggestions: {normalizedQ.data?.length ?? 0}</div>
            <div>Link proposals: {linksQ.data?.filter((l:any)=>l.source_id===selectedSourceId).length ?? 0}</div>
            <div>Merge proposals: {mergesQ.data?.length ?? 0}</div>
            <div>Provenance records: {provenanceQ.data?.length ?? 0}</div>
            <details><summary className="cursor-pointer">Chunk review</summary>{(sourceChunksQ.data ?? []).slice(0,3).map((c:any)=> {
              const meta = c.metadata_json ? JSON.parse(c.metadata_json) : {}
              return <div key={c.id} className="mt-1 p-1 bg-zinc-900 rounded">
                <div>{c.stable_chunk_id}</div>
                <div className="text-zinc-400">{c.text.slice(0,140)}</div>
                <div className="text-[10px] text-cyan-200">section:{meta.section_label ?? 'unknown'} signal:{meta.signal_score ?? 'n/a'} hint:{meta.likely_content_type ?? 'n/a'}</div>
              </div>
            })}</details>
            <details><summary className="cursor-pointer">Normalization / merge review</summary>
              {(normalizedQ.data ?? []).slice(0,5).map((n:any)=> <div key={n.id} className="mt-1 p-1 bg-zinc-900 rounded">{n.normalized_term} ({n.confidence})</div>)}
              {(mergesQ.data ?? []).slice(0,5).map((m:any)=> <div key={m.id} className="mt-1 p-1 bg-zinc-900 rounded flex justify-between"><span>merge #{m.id} ({m.confidence})</span><button onClick={()=>apiPost(`/merge-proposals/${m.id}/review`, {decision:'approved',review_notes:'accepted'})} className="text-cyan-300">approve</button></div>)}
            </details>
          </div> : selectedNode ? <div>
            <div className="font-semibold">{selectedNode.title}</div>
            <div className="text-xs text-zinc-400">{selectedNode.type} • {selectedNode.status}</div>
            <p className="text-sm mt-2">{selectedNode.summary}</p>
          </div> : <div className="text-sm text-zinc-500">Select a source or node to inspect extracted evidence and provenance.</div>}
        </aside>
      </div>
    </div>
  )
}

function colorByType(type: string) {
  if (type === 'blocker') return '#ff4d4f'
  if (type === 'breakthrough') return '#f8ca46'
  if (type === 'hypothesis') return '#9b7bff'
  if (type === 'source') return '#4da6ff'
  if (type === 'theory') return '#3dd68c'
  return '#2b6cb0'
}
