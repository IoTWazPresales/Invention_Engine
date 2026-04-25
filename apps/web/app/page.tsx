import Link from 'next/link'
import { apiGet, apiPost } from '@/lib/api'
import { Workspace } from '@/lib/types'

export default async function Page() {
  let workspaces: Workspace[] = []
  try {
    workspaces = await apiGet<Workspace[]>('/workspaces')
  } catch {}

  return (
    <main className="p-8">
      <div className="flex items-center justify-between mb-6">
        <h1 className="text-2xl font-semibold">DISCOVERY OS</h1>
        <form
          action={async () => {
            'use server'
            await apiPost('/workspaces', {
              title: 'New Discovery Workspace',
              description: 'Local-first memory palace workspace',
              root_question: 'What must become true before this concept is plausible?',
              objective: 'Map blockers and breakthroughs'
            })
          }}
        >
          <button className="px-4 py-2 panel">Create Workspace</button>
        </form>
      </div>
      <div className="grid gap-3">
        {workspaces.map((ws) => (
          <Link className="panel p-4 block hover:border-cyan-300" href={`/workspace/${ws.id}`} key={ws.id}>
            <div className="font-medium">{ws.title}</div>
            <div className="text-sm text-zinc-400">{ws.root_question}</div>
          </Link>
        ))}
      </div>
    </main>
  )
}
