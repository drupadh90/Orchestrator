import { confirm } from '@tauri-apps/plugin-dialog'
import { invoke } from '@tauri-apps/api/core'
import { ArrowUpRight, Plus, RefreshCw, Pencil, BrainCircuit, Bot, Ellipsis } from 'lucide-preact'
import { useState } from 'preact/hooks'
import { type Agent, type Run, active, agentStatus, call, message, providers } from './client'
import { Emblem, Heading, Notice } from './ui'
import { EditModel, type Preset } from './EditModel'
import './connect.css'

type ManagedPlan = { token: string, publisher: string, version: string, url: string, sha256: string, executable: string, bytes: number }
type Action = 'install' | 'login' | 'verify' | 'update' | 'repair' | 'uninstall'
const actions = { install: 'Connect', login: 'Sign in', verify: 'Verify', update: 'Reinstall pinned version', repair: 'Repair', uninstall: 'Uninstall' }
const bots = [
  { name: 'Grok Bot', provider: 'grok-bot', guide: 'https://docs.grok.com/grok-bot/routine-triggers',
    detail: 'Send a routine webhook. A receipt confirms submission only. Check Bot chat for results.' },
  { name: 'Claude Duet', provider: null, guide: 'https://support.claude.com/en/articles/17631495-get-started-with-claude-duet',
    detail: 'Anthropic documents interaction in the app. No verified direct task and reply API for Duet.' },
  { name: 'ChatGPT Dots', provider: 'chatgpt-dots', guide: 'https://developers.openai.com/plugins/build/mcp-events',
    detail: 'Ask a subscribed dot through a self-hosted MCP Events bridge with an answer tool.' },
  { name: 'Muse', provider: null, guide: 'https://about.fb.com/news/2026/12/muse-network-connect-your-muses-and-get-more-done-together/',
    detail: 'Muse Network connects personal assistants. No verified external task API. Muse Code is a separate CLI.' }
] as const

const dotsStatus = 'subscription checked — reply unverified'
const isLocal = (a: Agent) => a.provider === 'ollama' || a.provider?.endsWith('-local')

export function Agents({ agents, runs, show, edit, scanning, scan, addProject, chat, hasProject, onSettings }: {
  agents: Agent[]
  runs: Run[]
  show: (run: Run) => void
  edit: (agent: Agent | 'api' | null) => void
  scanning: boolean
  scan: () => void
  addProject: () => void
  chat: () => void
  onSettings: () => void
  hasProject: boolean
}) {
  const [error, setError] = useState('')
  const [info, setInfo] = useState('')
  const [busy, setBusy] = useState('')
  const [preset, setPreset] = useState<Preset>()
  const local = agents.filter(a => a.type !== 'api')
  const models = agents.filter(a => a.type === 'api')
  const connected = agents.some(a => a.connected)
  const installed = local.filter(a => a.path || a.managed || a.type === 'custom' || a.id === 'codex')
  const more = local.filter(a => !installed.includes(a))
  const inUse = runs.some(active)
  const wait = busy ? 'Wait for ' + busy + ' to finish' : ''
  const noScan = wait || (scanning ? 'A scan is running' : inUse ? 'Finish or stop active runs before rescanning' : '')

  async function perform(label: string, action: () => Promise<void>) {
    if (busy) return
    setBusy(label)
    setError('')
    setInfo('')
    try { await action() } catch (e) { setError(message(e)) } finally { setBusy('') }
  }
  const link = (url: string) => perform('Opening guide', () => invoke('open_link', { url }))
  const test = (agent: Agent, verifyEdit = false) => perform('Checking ' + agent.name, async () => {
    if (agent.register && !await confirm(agent.register +
      '\n\nRegister a new test folder as a persistent project in ' + agent.name +
      ' and start a thread? Manage the project in that app afterwards.', { kind: 'warning' })) return
    const confirmedWebhook = agent.provider === 'grok-bot'
    if (confirmedWebhook && !await confirm('Submit a real event to the Grok Bot routine at ' + agent.model +
      '? This may trigger external actions and charges. A receipt only confirms delivery.', { kind: 'warning' })) return
    if (!confirmedWebhook && agent.remoteAction && !agent.register && !await confirm('Test ' + agent.name + ' at ' + agent.model +
      '? This may trigger external actions or charges. Only continue if you trust the service.', { kind: 'warning' })) return
    if (verifyEdit && !await confirm('Use Claude Code to create hello.txt in a disposable directory? This checks exact bytes and may use credits.', { kind: 'warning' })) return
    if (!verifyEdit && agent.type !== 'api' && agent.path && !await confirm('Run a test prompt using ' + agent.path +
      '? Check the executable and publisher first. This may use provider credits. Local processes can see command-line prompts.', { kind: 'warning' })) return
    show(await call<Run>('agent.test', { id: agent.id, confirmedWebhook, approvedRegistration: agent.register, verifyEdit }))
  })
  const install = (agent: Agent) => perform('Installing ' + agent.name, async () => {
    const plan = await call<{token: string, command: string[], url: string, executable: string}>('agent.plan', { id: agent.id })
    if (await confirm([plan.command.join(' '), plan.executable, plan.url,
      'This third-party installer may change system settings or PATH.'].join('\n\n'),
      { title: 'Install ' + agent.name + '?', kind: 'warning', okLabel: 'Install' })) {
      show(await call<Run>('agent.install', { id: agent.id, token: plan.token, confirmed: true }))
    }
  })
  const manage = (action: Action) => perform('Codex · ' + actions[action], async () => {
    const plan = await call<ManagedPlan>('agent.plan', { id: 'codex', action })
    const download = ['install', 'repair', 'update'].includes(action)
    const check = ['install', 'login', 'verify'].includes(action)
    const prompt = [
      plan.publisher + ' Codex ' + plan.version, plan.executable,
      action === 'update' ? 'Reinstall this pinned version. This does not check for a newer release.' : '',
      download ? 'Download ' + Math.ceil(plan.bytes / 1048576) + ' MiB from ' + plan.url + '\nSHA-256 ' + plan.sha256 +
        '\nThis installs the pinned CLI for this workspace without admin access or PATH changes.' : '',
      check ? 'Sign in with ChatGPT if prompted. A real coding task may use credits. It must write exactly “Hello Orchestrator” to hello.txt in a disposable Git repository.' : '',
      action === 'uninstall' ? 'Remove this managed copy? Your account settings and any separate system installation remain.' : ''
    ].filter(Boolean).join('\n\n')
    if (!await confirm(prompt, { title: actions[action] + ' managed Codex?', okLabel: actions[action], kind: 'warning' })) return
    const result = await call<{ message: string }>('agent.install', { id: 'codex', action, token: plan.token, confirmed: true })
    setInfo(result.message)
  })

  function row(agent: Agent) {
    const status = agent.connected && agent.provider === 'chatgpt-dots'
      ? { label: dotsStatus, tone: 'warning' } : agentStatus(agent)
    const latest = runs.find(r => r.agent === agent.id && r.test && active(r))
    const missing = !agent.path && agent.type === 'cli' && agent.status !== 'scanning'
    const codex = agent.id === 'codex' && agent.type === 'cli'
    const locked = agent.id.startsWith('!') || agent.kind === 'acp' || agent.kind === 'mcp' || agent.managed
    const disabled = wait || (agent.id.startsWith('!') ? 'Correct the adapter JSON and rescan' : agent.status === 'error'
      ? 'Check the executable and rescan' : agent.status === 'scanning' ? 'Waiting for discovery' : '')
    const manageReason = wait || (inUse ? 'Finish active runs before changing Codex' : '')
    const managedButton = (action: Action) => <button key={action} class={'button small ' + (action === 'install' ? 'primary' : '')}
      disabled={!!manageReason} title={manageReason || actions[action] + ' managed Codex'}
      onClick={() => manage(action)}>{actions[action]}</button>
    return <li key={agent.id} class="agent-row">
      {agent.type === 'api' ? <span class="emblem blue"><BrainCircuit size={19} /></span> : <Emblem id={agent.id} />}
      <div class="min-w-0">
        <div class="flex items-center gap-3">
          <h3 class="truncate" title={agent.name}>{agent.name}</h3>
          <code class="version truncate" title={agent.version || undefined}>{agent.version || '@' + agent.id}</code>
        </div>
        {agent.provider ? <div class="file-path">{providers[agent.provider]} · {agent.fileProposal ? 'File proposals' : agent.remoteAction ? 'External actions' : 'Chat only'} · {agent.model}</div>
          : agent.path && <div class="file-path">{agent.path}</div>}
        {codex && <p>{agent.managed ? 'Managed by Orchestrator' : 'Connect installs a separate, verified copy for this workspace.'}</p>}
        {agent.error && <pre class="error-text">{agent.error}</pre>}
        {agent.limitations && <details class="connection-notes">
          <summary>{agent.verification || 'untested'} · {agent.editVerified ? 'Goal editing verified' : 'Limits & setup'}</summary>
          <p>{agent.limitations}</p>
          {agent.capabilities?.includes('edit-files') && !agent.editVerified && <p>Automatic goal editing requires a verified file test.</p>}
          {agent.url && <button class="button small" disabled={!!wait} title={wait || agent.url} onClick={() => link(agent.url)}>Official guide <ArrowUpRight size={13} /></button>}
        </details>}
      </div>
      <span class={'status ' + status.tone}><span class="dot" />{status.label}</span>
      <div class="flex flex-wrap items-center justify-end gap-2">
        {codex && (agent.managed ? <>
          {managedButton('login')}{managedButton('verify')}
          <details class="managed-actions">
            <summary title="Manage Codex" aria-label="Manage Codex"><Ellipsis size={17} /></summary>
            {managedButton('repair')}{managedButton('update')}{managedButton('uninstall')}
          </details>
        </> : managedButton('install'))}
        {latest ? <button class="button small" onClick={() => show(latest)}>View test</button> :
          missing && !codex ? <button class="button small" disabled={!!wait} title={wait || agent.url}
            onClick={() => agent.install?.length ? install(agent) : link(agent.url)}>
            {agent.install?.length ? 'Install' : 'Guide'} <ArrowUpRight size={14} />
          </button> : !agent.managed && !(codex && missing) && <button class="button small"
            disabled={!!disabled} onClick={() => test(agent)}
            title={disabled || 'Check access to ' + agent.name + '. May use credits.'}>
            {codex ? 'Test PATH' : agent.connected ? 'Test again' : 'Connect / Test'}
          </button>}
        {agent.id === 'claude' && agent.connected && !latest && <button class="button small" disabled={!!disabled}
          title={disabled || 'Run a real file edit in a temporary directory'} onClick={() => test(agent, true)}>Verify edit</button>}
        {!locked && <button class="icon" disabled={!!wait} title={wait || 'Edit ' + agent.name} aria-label={'Edit ' + agent.name} onClick={() => edit(agent)}><Pencil size={15} /></button>}
      </div>
    </li>
  }
  const list = (group: Agent[]) => group.length > 0 && <ul class="panel divide-y divide-[var(--line)]">{group.map(row)}</ul>

  return <section class="page connect-board">
    <Heading title="Connect" detail="Test access before assigning work. Tests can use provider credits.">
      <button class="button" title={noScan || 'Check executable versions and sign-in'} onClick={scan} disabled={!!noScan}>
        <RefreshCw size={15} class={scanning ? 'animate-spin' : ''} />
        {scanning ? 'Scanning…' : 'Rescan PATH'}
      </button>
      <button class="button" onClick={() => edit(null)}><Plus size={15} /> Custom agent</button>
    </Heading>
    <div class="connect-feedback" role="status">
      {error && <Notice text={error} dismiss={() => setError('')} />}
      {(busy || info) && <p class="setup-strip">{busy ? busy + '…' : info}</p>}
    </div>
    <nav class="connection-jumps" aria-label="Connection groups">
      {['Coding agents', 'Bots', 'API models', 'Local models'].map((title, index) => <button key={title} class="button small"
        onClick={() => document.getElementById('connections-' + index)?.focus()}>{title}</button>)}
      {connected && <button class="button small primary ml-auto" onClick={hasProject ? chat : addProject}>{hasProject ? 'Open chat' : 'Add project'}</button>}
    </nav>
    <div class="section-label flex items-center justify-between"><h2 id="connections-0" tabIndex={-1}>Coding agents</h2>
      <span>Prompts and file paths may be visible to other local processes.</span></div>
    {list(installed)}
    {more.length > 0 && <details class="more-agents">
      <summary>All other coding agents · {more.length}</summary>
      {list(more)}
    </details>}
    <div class="section-label"><h2 id="connections-1" tabIndex={-1}>Bots</h2></div>
    <div class="bot-grid">
      {bots.map(bot => {
        const { provider } = bot
        const configured = models.find(a => a.provider === provider && a.connected) || models.find(a => a.provider === provider)
        return <article key={bot.name} class="panel">
          <div class="flex items-center gap-2"><Bot size={17} /><h3>{bot.name}</h3></div>
          <span class={'status ' + (configured?.connected ? provider === 'chatgpt-dots' ? 'warning' : 'positive' : '')}>
            {!provider ? 'Unsupported' : configured?.connected
              ? provider === 'grok-bot' ? 'Connected · submit only' : dotsStatus
              : configured ? 'Saved · untested' : 'Fixture-tested · live test pending'}
          </span>
          <p>{bot.detail}</p>
          <div class="flex gap-2 items-center">
            {provider && <button class="button small" disabled={!!wait} title={wait || 'Connect ' + bot.name}
              onClick={() => configured ? edit(configured) : setPreset({ name: bot.name, provider })}>{configured ? 'Configure' : 'Connect'}</button>}
            <button class="button small" disabled={!!wait} title={wait || bot.guide} onClick={() => link(bot.guide)}>
              {provider ? 'Guide' : 'Why unavailable'} <ArrowUpRight size={13} />
            </button>
          </div>
        </article>
      })}
    </div>
    {list(models.filter(a => bots.some(bot => bot.provider === a.provider)))}
    <div class="section-label flex items-center justify-between">
      <h2 id="connections-2" tabIndex={-1}>API models</h2>
      <button class="button small" onClick={() => edit('api')}><Plus size={14} /> API model</button>
    </div>
    {list(models.filter(a => !isLocal(a) && !bots.some(bot => bot.provider === a.provider)))}
    <p class="mt-2">Use a hosted model, custom endpoint or cloud coding service. Windows Credential Manager stores your keys.</p>
    <div class="section-label flex items-center justify-between">
      <h2 id="connections-3" tabIndex={-1}>Local models</h2>
      <div class="flex gap-2">
        <button class="button small" onClick={() => setPreset({ name: 'Ollama', provider: 'ollama' })}>+ Ollama</button>
        <button class="button small" onClick={() => setPreset({ name: 'Local model', provider: 'compatible-local' })}>+ Local endpoint</button>
        <button class="button small" onClick={onSettings}>Brain settings</button>
      </div>
    </div>
    {list(models.filter(isLocal))}
    <p>Connect to a running server on this PC or download an on-device brain in Settings.</p>
    {preset && <EditModel preset={preset} agent={null} close={() => setPreset(undefined)} saved={() => { setInfo('Profile saved. A successful connection check enables tasks.') }} />}
  </section>
}
