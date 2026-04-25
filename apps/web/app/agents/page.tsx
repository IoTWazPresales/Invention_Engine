const roles = ['Researcher','Evidence Extractor','Claim Mapper','Math Analyst','Physics Analyst','Contradiction Checker','Dependency Mapper','Breakthrough Planner','Cross-Domain Bridge Finder','Hypothesis Generator','Experiment Designer','Feasibility Reviewer','Skeptic','Synthesizer','Synthesis Director']

export default function AgentsPage() {
  return <main className="p-8"><h1 className="text-xl font-semibold">Agent Registry</h1><div className="grid grid-cols-2 gap-2 mt-3">{roles.map((r)=> <div key={r} className="panel p-3 text-sm">{r}</div>)}</div></main>
}
