'use client'

import { useEffect, useState } from 'react'
import { apiGet, apiPost } from '@/lib/api'

export default function SettingsPage() {
  const [data, setData] = useState<any>(null)
  const [msg, setMsg] = useState('')

  async function load() {
    const out = await apiGet<any>('/providers/settings')
    setData(out)
  }

  useEffect(() => { load().catch(()=>{}) }, [])

  async function save(provider: string, enabled: boolean, model: string, apiKey: string) {
    await apiPost('/providers/settings', { provider, enabled, model, api_key: apiKey })
    setMsg(`Saved ${provider} settings.`)
    await load()
  }

  if (!data) return <main className="p-8">Loading provider settings...</main>

  return (
    <main className="p-8 space-y-4 max-w-3xl mx-auto">
      <h1 className="text-2xl font-semibold">Provider / Council Settings</h1>
      <p className="text-zinc-400 text-sm">Configure BYOK readiness and council strategy surfaces (OpenAI, Anthropic, xAI).</p>
      {msg && <div className="text-cyan-300 text-sm">{msg}</div>}
      {Object.entries<any>(data.providers).map(([provider, cfg]) => <ProviderRow key={provider} provider={provider} cfg={cfg} onSave={save} />)}
      <div className="panel p-3 text-sm">
        <div className="font-medium">Council strategy</div>
        <div>Mode: {data.council?.mode}</div>
        <div>Stages: {(data.council?.strategy ?? []).join(' -> ')}</div>
      </div>
    </main>
  )
}

function ProviderRow({ provider, cfg, onSave }: { provider: string; cfg: any; onSave: (p: string, e: boolean, m: string, k: string) => Promise<void> }) {
  const [enabled, setEnabled] = useState<boolean>(!!cfg.enabled)
  const [model, setModel] = useState<string>(cfg.model || '')
  const [apiKey, setApiKey] = useState<string>('')
  return <div className="panel p-3 space-y-2">
    <div className="font-medium uppercase">{provider}</div>
    <label className="text-sm flex items-center gap-2"><input type="checkbox" checked={enabled} onChange={(e)=>setEnabled(e.target.checked)} /> Enabled</label>
    <input className="w-full bg-zinc-900 p-2 rounded border border-zinc-700 text-sm" value={model} onChange={(e)=>setModel(e.target.value)} placeholder="Model name" />
    <input className="w-full bg-zinc-900 p-2 rounded border border-zinc-700 text-sm" value={apiKey} onChange={(e)=>setApiKey(e.target.value)} placeholder="API key (optional, stored in-memory)" />
    <div className="text-xs text-zinc-400">Configured key: {cfg.has_api_key ? 'yes' : 'no'}</div>
    <button className="px-3 py-1 bg-zinc-800 rounded text-sm" onClick={()=>onSave(provider, enabled, model, apiKey)}>Save</button>
  </div>
}
