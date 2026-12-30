import { FolderGit2, FolderPlus, GitBranch, GitCommitHorizontal, RefreshCw } from 'lucide-preact'
import { type Project } from './client'
import { Heading, Notice } from './ui'

export function Projects({ projects, selected, choose, add, refresh, busy }: {
  projects: Project[], selected?: Project, choose: (path: string) => void, add: () => void,
  refresh: () => void, busy: boolean
}) {
  const wait = busy ? 'Wait for the project list to finish updating' : undefined
  return (
    <div class="page">
      <Heading title="Projects" detail="Choose a folder for your next task.">
        <button class="button" onClick={refresh} disabled={busy} title={wait}><RefreshCw size={15} /> Refresh</button>
        <button class="button primary" onClick={add} disabled={busy} title={wait}><FolderPlus size={15} /> Add project</button>
      </Heading>
      {!projects.length && <p class="panel p-5">Start with a Git repository to keep each agent’s changes on a separate branch.</p>}
      {projects.map(project => (
        <section key={project.path} class="panel p-5 mb-4">
          <div class="flex gap-4 items-center">
            <FolderGit2 class="mint" size={24} />
            <div class="min-w-0 flex-1">
              <h3>{project.name}</h3>
              <code class="file-path">{project.path}</code>
            </div>
            {selected?.path === project.path && <span class="status positive"><span class="dot" />Selected</span>}
            <button class="button" disabled={busy} title={wait} onClick={() => choose(project.path)}>
              {selected?.path === project.path ? 'Open chat' : 'Switch project'}
            </button>
          </div>
          {project.git && <>
            <div class="flex gap-3 items-center mt-4 text-sm">
              <GitBranch size={16} />
              <code class="truncate">{project.branch || 'Detached HEAD'}</code>
              <span class={project.dirty ? 'warning' : 'positive'}>{project.dirty ? 'Uncommitted changes' : 'Clean'}</span>
            </div>
            <h2 class="section-label">Recent commits</h2>
            {project.commits.map(commit => <div key={commit} class="flex gap-3 items-center mt-2 text-sm">
              <GitCommitHorizontal size={15} class="muted shrink-0" />
              <code class="truncate" title={commit}>{commit}</code>
            </div>)}
            {!project.commits.length && <p>No commits found.</p>}
          </>}
          {!project.git && !project.error && <p class="warning mt-4">No Git repository. Running here requires confirmation and changes the folder directly.</p>}
          {project.error && <div class="mt-4"><Notice text={project.error} /></div>}
        </section>
      ))}
    </div>
  )
}
