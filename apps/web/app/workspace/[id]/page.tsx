import WorkspaceShell from '@/components/workspace-shell'

export default async function WorkspacePage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params
  return <WorkspaceShell workspaceId={Number(id)} />
}
