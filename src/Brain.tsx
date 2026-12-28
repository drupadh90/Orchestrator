import { confirm } from '@tauri-apps/plugin-dialog'
import { useState } from 'preact/hooks'
import { call, message, type Agent, type Brain, type Workspace, type Settings } from './client'
import { Modal, Notice } from './ui'

const names: Record<string, string> = { low: 'Low-end', balanced: 'Balanced', performance: 'Performance', rules: 'Rules only', provider: 'Connected provider' }
const size = (bytes: number) => bytes >= 1e9 ? (bytes / 1e9).toFixed(2) + ' GB' : Math.ceil(bytes / 1e6) + ' MB'
const eligible = (a: Agent) => a.connected && !a.remoteAction && (a.type === 'api' || ['claude','codex','grok'].includes(a.id))

export function BrainStatus({ workspace, open }: {workspace: Workspace, open: () => void}) {
  const { brain, settings } = workspace
  const id = settings.brainTier || 'rules'
  const model = brain.tiers.find(t => t.id === id)
  const dl = brain.download
  return <button class="button small truncate min-w-0" title="Brain settings" onClick={open}>
    <span class={'dot ' + (brain.awake ? 'positive' : '')} />
    {names[id]}{model ? ' · ' + model.name.split(' ')[0] + (brain.awake ? ' · Awake · ' + Math.round(brain.usedMiB) + ' MiB' :
      !model.installed || !brain.runtime ? ' · Rules fallback' : ' · Asleep') : settings.conductor ? ' · @' + settings.conductor : ''}
    {dl && !dl.done && ' · ' + Math.floor(dl.received * 100 / dl.total) + '%'}
  </button>
}

type Props = { brain: Brain, draft: Settings, edit: (s: Partial<Settings>) => void, agents: Agent[] }
function Picker({ brain, draft, edit, agents }: Props) {
  const current = draft.brainTier || 'rules'
  const choices = agents.filter(eligible)
  return <>
    <p class="muted mb-3">{(brain.ramMiB / 1024).toFixed(1)} GiB of system RAM · Suggested starting point: {names[brain.recommended]}.
      {!brain.runtime && ' The first local model also needs a ' + size(brain.runtimeSize) + ' CPU runtime.'}</p>
    <div class="panel divide-y divide-[var(--line)]">
      {['rules', ...brain.tiers.map(t => t.id), 'provider'].map(id => {
        const tier = brain.tiers.find(t => t.id === id)
        return <label key={id} class="setting">
          <div><h3>{names[id]}{id === brain.recommended && ' · Recommended'}</h3>
          <p>{tier ? tier.name + ' · ' + (tier.installed ? 'On disk' : size(tier.size) + ' download') + ' · ' + tier.ram + ' estimated RAM · ' + tier.context + ' tokens'
            : id === 'rules' ? 'No download. Explicit routing and local report summaries.'
            : 'No download. Sends messages, project names and report excerpts to the selected provider. Charges may apply.'}</p></div>
          <input type="radio" name="tier" aria-label={names[id]} checked={current === id} disabled={id === 'provider' && !choices.length}
            onChange={() => edit({ brainTier: id, conductor: id === 'provider' ? choices[0]?.id : '' })}/>
        </label>
      })}
    </div>
    {current === 'provider' && <label class="field mt-3">Planner
      <select value={draft.conductor} onChange={e => edit({ conductor: e.currentTarget.value })}>
        {choices.map(a => <option key={a.id} value={a.id}>{a.name}</option>)}
      </select>
    </label>}
    {!choices.length && <p class="muted mt-2">Connect a text API, Codex, Claude Code or Grok Build in Agents to use a provider.</p>}
  </>
}

export function BrainSetup({ workspace, refresh }: { workspace: Workspace, refresh: () => void }) {
  const { brain, settings, agents } = workspace
  const [draft, setDraft] = useState(settings)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const model = brain.tiers.find(t => t.id === draft.brainTier)
  const download = model && (!model.installed || !brain.runtime)
  async function finish(skip: boolean) {
    if (busy) return
    setBusy(true)
    try {
      if (!skip && download) await call('brain.manage', { action: 'download', tier: model.id, confirmed: true })
      await call('settings.save', { brainSetup: true, brainTier: skip ? 'rules' : draft.brainTier, conductor: skip ? '' : draft.conductor })
      refresh()
    } catch (e) { setError(message(e)); setBusy(false) }
  }
  return <Modal title="Choose how Orchestrator plans tasks" close={() => finish(true)} wide>
    <div class="dialog-form">
      <Picker brain={brain} draft={draft} agents={agents} edit={s => setDraft({ ...draft, ...s })}/>
      <p class="mt-3">You can change this in Settings. Workers still use their own accounts.</p>
      {error && <Notice text={error}/>}
      <div class="flex justify-end gap-2 mt-4">
        <button type="button" class="button" disabled={busy} onClick={() => finish(true)}>Skip</button>
        <button type="button" class="button primary" disabled={busy} onClick={() => finish(false)}>{download ? 'Download and use' : 'Continue'}</button>
      </div>
    </div>
  </Modal>
}

export function BrainSettings(props: Props & { refresh: () => Promise<void> }) {
  const { draft, brain, edit, refresh } = props
  const [error, setError] = useState('')
  const [note, setNote] = useState('')
  const dl = brain.download
  const selected = brain.tiers.find(t => t.id === draft.brainTier)
  async function manage(action: string, tier?: string) {
    setError('')
    setNote('')
    try {
      if (action === 'delete' && !await confirm('Delete the ' + names[tier!] + ' model and any partial download? Rules will remain available.', { kind: 'warning' })) return
      if (action === 'forget') {
        if (!await confirm('Forget this project’s conversation? Run reports and worktrees will remain.', { kind: 'warning' })) return
        await call('brain.forget', { confirmed: true })
        setNote('Conversation cleared.')
      } else await call('brain.manage', { action, tier, confirmed: true })
      await refresh()
    } catch (e) { setError(message(e)) }
  }
  const controls = [
    ['brainIdle', 'Model idle timeout (seconds)', 10, 3600],
    ['maxIterations', 'Iterations per coding agent', 1, 32],
    ['maxPaidRuns', 'Paid attempts per goal', 0, 128],
    ['maxGoalMinutes', 'Minutes per goal', 1, 1440],
  ] as const
  return <>
    <h2 class="section-label">Brain</h2>
    <Picker {...props} />
    <div class="panel divide-y divide-[var(--line)] mt-3">
      {dl && !dl.done ? <div class="setting" role="status">
        <div><h3>Downloading {names[dl.tier] || 'runtime'} · {Math.floor(100 * dl.received / dl.total)}%</h3>
          <progress value={dl.received} max={dl.total} /></div>
        <button type="button" class="button small" onClick={() => manage('cancel')}>Pause download</button>
      </div> : selected && <div class="setting">
        <p>Downloads are stored in this workspace. Save changes to switch models.</p>
        <div class="flex gap-2">
          {(!selected.installed || !brain.runtime || dl?.error) && <button type="button" class="button small" onClick={() => manage('download', selected.id)}>{selected.partial ? 'Resume' : 'Download'}</button>}
          {(selected.installed || !!selected.partial) && <button type="button" class="button small" onClick={() => manage('delete', selected.id)}>Delete</button>}
        </div>
      </div>}
      {controls.map(([key, title, min, max]) => <label class="setting" key={key}><h3>{title}</h3>
        <input type="number" min={min} max={max} required value={draft[key]} onInput={e => edit({ [key]: Number(e.currentTarget.value) })}/>
      </label>)}
      <div class="setting"><p>Chat history stays in this workspace. Clearing it leaves reports intact.</p>
        <button class="button small" type="button" onClick={() => manage('forget')}>Forget conversation</button>
      </div>
    </div>
    {note && <p role="status">{note}</p>}
    {(error || dl?.error) && <Notice text={error || dl?.error || ''} />}
  </>
}
