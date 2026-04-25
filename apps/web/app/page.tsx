'use client'

import { useEffect, useState } from 'react'
import Link from 'next/link'
import { apiGet, apiPost } from '@/lib/api'
import { Workspace } from '@/lib/types'

export default function Page() {
  const [target, setTarget] = useState('')
  const [objective, setObjective] = useState('')
  const [busy, setBusy] = useState(false)
  const [boot, setBoot] = useState<any>(null)
  const [error, setError] = useState<string | null>(null)
  const [workspaces, setWorkspaces] = useState<Workspace[]>([])

  useEffect(() => {
    apiGet<Workspace[]>('/workspaces').then(setWorkspaces).catch(()=>{})
  }, [])

  async function startEngine() {
    if (!target.trim()) return
    try {
      setError(null)
      setBusy(true)
      const out = await apiPost<any>('/engine/start', {
        invention_target: target.trim(),
        objective: objective.trim(),
        mode: 'map_only',
        retrieval_depth: 2,
        grounded_only: true,
        council_mode: 'grounded',
      })
      setBoot(out)
      setBusy(false)
      const fresh = await apiGet<Workspace[]>('/workspaces')
      setWorkspaces(fresh)
    } catch (e:any) {
      setBusy(false)
      setError(e.message || 'Failed to start invention engine.')
    }
  }

  return (
    <main className="p-8 max-w-5xl mx-auto space-y-6">
      <section className="panel p-6 space-y-4">
        <h1 className="text-3xl font-semibold">What are we inventing today?</h1>
        <p className="text-zinc-400 text-sm">Start with one concept and let the engine run the first autonomous map-reality pass.</p>
        <input
          className="w-full bg-zinc-900 p-3 rounded border border-zinc-700"
          placeholder="Fusion Energy Reactor / Flying car without fans / Affordable advanced prosthetic limb"
          value={target}
          onChange={(e) => setTarget(e.target.value)}
        />
        <details className="text-sm">
          <summary className="cursor-pointer text-zinc-300">Advanced controls (optional)</summary>
          <textarea
            className="w-full mt-2 bg-zinc-900 p-2 rounded border border-zinc-700"
            rows={3}
            placeholder="Optional objective for the first pass"
            value={objective}
            onChange={(e)=>setObjective(e.target.value)}
          />
          <div className="text-zinc-500 mt-1">Default strategy: map-only, grounded-first, retrieval depth 2.</div>
        </details>
        <button onClick={startEngine} disabled={busy} className="px-4 py-2 rounded bg-cyan-700 hover:bg-cyan-600 disabled:opacity-50">
          {busy ? 'Engine booting...' : 'Start invention engine'}
        </button>
        {error && <div className="text-red-300 text-sm">{error}</div>}
      </section>

      {boot && <section className="panel p-4 space-y-2">
        <div className="font-semibold">Current state after boot</div>
        <div className="text-sm text-zinc-300">Workspace #{boot.workspace_id} • Retrieval session #{boot.retrieval_session_id ?? 'n/a'} • Report #{boot.report_id ?? 'n/a'}</div>
        <div className="text-sm text-zinc-400">Accepted sources: {(boot.accepted_source_ids ?? []).length}</div>
        <div className="space-y-1 max-h-56 overflow-auto text-xs">
          {(boot.activity ?? []).map((a:any, idx:number)=><div key={idx} className="bg-zinc-900 rounded p-2">[{a.status}] {a.detail}</div>)}
        </div>
        <Link href={`/workspace/${boot.workspace_id}`} className="inline-block px-3 py-2 bg-zinc-800 rounded text-sm">Open live workspace</Link>
      </section>}

      <section className="panel p-4">
        <div className="font-semibold mb-2">Recent invention workspaces</div>
        <div className="grid gap-2">
          {workspaces.map((ws) => (
            <Link className="panel p-3 block hover:border-cyan-300" href={`/workspace/${ws.id}`} key={ws.id}>
              <div className="font-medium">{ws.title}</div>
              <div className="text-sm text-zinc-400">{ws.root_question}</div>
            </Link>
          ))}
        </div>
      </section>
    </main>
  )
}
