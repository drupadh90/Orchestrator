import { confirm } from '@tauri-apps/plugin-dialog'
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
    const target = agents.find(item => item.id === id)
    if (target?.register && !await confirm(target.register +
      '\n\nRegister a new test directory as a persistent project in ' + target.name +
      ' and start a test thread? Manage the project in that app afterwards.', { kind: 'warning' })) return
    const confirmedWebhook = target?.provider === 'grok-bot'
    if (confirmedWebhook && !await confirm('Submit a real test to the Grok Bot routine at ' + target.model +
      '? This may run the routine and incur charges. A receipt only confirms delivery. Check its chat for results.', { kind: 'warning' })) return
    if (!confirmedWebhook && target?.remoteAction && !target.register && !await confirm('Test ' + target.name + ' at ' + target.model +
      '? Webhook tests can perform external actions. Only continue if you trust the service.', { kind: 'warning' })) return
    setTesting(id)
    setError('')
    try {
      show(await call<Run>('agent.test', { id, confirmedWebhook, approvedRegistration: target?.register }))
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
  async function install(agent: Agent) {
    try {
      if (!agent.install?.length) return await invoke('open_link', { url: agent.url })
      const plan = await call<{token: string, command: string[], url: string, executable: string}>('agent.plan', { id: agent.id })
      if (await confirm([plan.command.join(' '), plan.executable, plan.url, 'This can download and run third-party software.'].join('\n\n'),
        { title: 'Install ' + agent.name + '?', kind: 'warning', okLabel: 'Install' })) {
        show(await call<Run>('agent.install', { id: agent.id, token: plan.token, confirmed: true }))
      }
    } catch (e) {
      setError(message(e))
    }
  }

  return (
    <section class="page">
      <Heading title="Agents" detail="Rescan PATH for version and login checks. Connect a tool to test it.">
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
            ? 'Connect / Test checks access or sends a short prompt. Provider charges may apply.'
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
          <span aria-live="polite">{index ? found + ' of ' + local.length + ' installed' : 'Text models and remote services'}</span>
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
              {agent.provider ? <div class="file-path">{providers[agent.provider]} · {agent.fileProposal ? 'Isolated file proposals' : agent.remoteAction ? 'External actions' : 'Chat only'} · {agent.model}</div>
                : agent.path && <div class="file-path" title={agent.path}>{agent.capabilities && !agent.capabilities.includes('edit-files') ? 'Chat only · ' : ''}{agent.path}</div>}
              {agent.error && <pre class="error-text">{agent.error}</pre>}
            </div>
            <span class={`status ${status.tone}`}>
              <span class="dot" />
              {status.label}
            </span>
            <div class="flex items-center justify-end gap-2">
              {!agent.path && agent.type === 'cli' && agent.status !== 'scanning' ?
                <button class="button small" onClick={() => install(agent)}
                  aria-label={'Install or open instructions for ' + agent.name}>
                  Install <ArrowUpRight size={14} />
                </button>
                : <button class="button small" disabled={!!testing || agent.status === 'scanning' || agent.id.startsWith('!')}
                    onClick={() => latest && active(latest) ? show(latest) : test(agent.id)}
                    title={'Check access to ' + agent.name + '. May use provider credits.'}>
                    {testing === agent.id ? 'Starting…' : latest && active(latest) ? 'View test' : agent.connected ? 'Test again' : 'Connect / Test'}
                  </button>}
              <button class="icon" disabled={agent.id.startsWith('!') || agent.kind === 'acp' || agent.kind === 'mcp'} aria-label={'Edit ' + agent.name} onClick={() => edit(agent)}><Pencil size={15} /></button>
            </div>
          </li>
          )
        })}
        {!group.length && <li class="p-5 muted">No agents found. Check your PATH and rescan.</li>}
        </ul>
      </section>)}
      {(connected || runs.some(run => !run.test)) && <p class="mt-3">Connection checks can send prompts to the selected agent. Provider charges may apply.</p>}
    </section>
  )
}
