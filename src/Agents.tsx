import { invoke } from '@tauri-apps/api/core'
import { ArrowUpRight, Plus, RefreshCw, Pencil, BrainCircuit } from 'lucide-preact'
import { useState } from 'preact/hooks'
import { type Agent, type Run, active, agentStatus, call, message, providers } from './client'
import { Emblem, Heading, Notice } from './ui'

export function Agents({ agents, runs, show, edit, scanning, scan, addProject, chat, hasProject }: {
  agents: Agent[]
  runs: Run[]
  show: (run: Run) => void
  edit: (agent: Agent | 'api' | null) => void
  scanning: boolean
  scan: () => void
  addProject: () => void
  chat: () => void
  hasProject: boolean
}) {
  const [error, setError] = useState('')
  const [testing, setTesting] = useState('')
  async function test(id: string) {
    setTesting(id)
    setError('')
    try {
      show(await call<Run>('agent.test', { id }))
    } catch (e) {
      setError(message(e))
    } finally {
      setTesting('')
    }
  }
  const local = agents.filter(a => a.type !== 'api')
  const models = agents.filter(a => a.type === 'api')
  const found = local.filter(a => a.path).length
  const connected = agents.some(a => a.connected)
  async function install(url: string) {
    try {
      await invoke('open_link', { url })
    } catch (e) {
      setError(message(e))
    }
  }

  return (
    <section class="page">
      <Heading title="Agents" detail="Connect coding tools and text models.">
        <button class="button" onClick={scan} disabled={scanning}>
          <RefreshCw size={15} class={scanning ? 'animate-spin' : ''} />
          {scanning ? 'Scanning…' : 'Rescan PATH'}
        </button>
        <button class="button" onClick={() => edit('api')}><Plus size={15} /> API model</button>
        <button class="button primary" onClick={() => edit(null)}><Plus size={15} /> Custom agent</button>
      </Heading>
      {error && <Notice text={error} dismiss={() => setError('')} />}
      {!runs.some(run => !run.test) && <div class="setup-strip flex items-center gap-4">
        <div class="min-w-0 flex-1">
          <h3>{!connected ? '1 · Connect your first agent' : !hasProject ? '2 · Choose a project' : '3 · Give your agent a task'}</h3>
          <p class="mt-1">{!connected
            ? 'Connect / Test sends “Reply with exactly: OK”. Your provider may charge for this request.'
            : !hasProject ? 'Select a Git repository. Each coding run gets its own branch and worktree.'
            : 'Start a chat and address your agent by name.'}</p>
        </div>
        {connected && <button class="button small" onClick={hasProject ? chat : addProject}>
          {hasProject ? 'Open chat' : 'Add project'}
        </button>}
      </div>}
      {[models, local].map((group, index) => !group.length && !index ? null : <section key={index}>
        <div class="section-label flex items-center justify-between">
          <h2>{index ? 'Command line' : 'API models'}</h2>
          <span aria-live="polite">{index ? found + ' of ' + local.length + ' installed' : 'Text only · No file access'}</span>
        </div>
        <ul class="panel divide-y divide-[var(--line)]">
        {group.map(agent => {
          const status = agentStatus(agent)
          const latest = runs.find(r => r.agent === agent.id && r.test)
          return (
          <li key={agent.id} class="agent-row">
            {agent.type === 'api' ? <span class="emblem blue"><BrainCircuit size={19} /></span> : <Emblem id={agent.id} />}
            <div class="min-w-0">
              <div class="flex items-center gap-3">
                <h3 class="truncate" title={agent.name}>{agent.name}</h3>
                <code class="version truncate" title={agent.version || undefined}>
                  {agent.version || '@' + agent.id}
                </code>
              </div>
              {agent.provider ? <div class="file-path">{providers[agent.provider]} · {agent.model}</div>
                : agent.path && <div class="file-path" title={agent.path}>{agent.path}</div>}
              {agent.error && <pre class="error-text">{agent.error}</pre>}
            </div>
            <span class={`status ${status.tone}`}>
              <span class="dot" />
              {status.label}
            </span>
            <div class="flex items-center justify-end gap-2">
              {!agent.path && agent.type === 'cli' ?
                <button class="button small" onClick={() => install(agent.url)}
                  aria-label={'Open install instructions for ' + agent.name}>
                  Install <ArrowUpRight size={14} />
                </button>
                : <button class="button small" disabled={!!testing}
                    onClick={() => latest && active(latest) ? show(latest) : test(agent.id)}
                    title={'Send “Reply with exactly: OK” to ' + agent.name + '. May use provider credits.'}>
                    {testing === agent.id ? 'Starting…' : latest && active(latest) ? 'View test' : agent.connected ? 'Test again' : 'Connect / Test'}
                  </button>}
              <button class="icon" aria-label={'Edit ' + agent.name} onClick={() => edit(agent)}><Pencil size={15} /></button>
            </div>
          </li>
          )
        })}
        {!group.length && <li class="p-5 muted">No agents found. Check your PATH and rescan.</li>}
        </ul>
      </section>)}
      {(connected || runs.some(run => !run.test)) && <p class="mt-3">Tests send “Reply with exactly: OK” to the selected agent. Your provider may charge for this request.</p>}
    </section>
  )
}
