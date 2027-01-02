import { confirm } from '@tauri-apps/plugin-dialog'
import { useEffect, useRef, useState } from 'preact/hooks'
import { invoke } from '@tauri-apps/api/core'
import { call, message, type Agent, type Brain, type Workspace, type Settings } from './client'
import { Modal, Notice } from './ui'

const names: Record<string, string> = { low: 'Low-end', balanced: 'Balanced', performance: 'Performance', rules: 'Rules only', provider: 'Connected provider' }
const size = (bytes: number) => bytes >= 1e9 ? (bytes / 1e9).toFixed(2) + ' GB' : Math.ceil(bytes / 1e6) + ' MB'
const eligible = (a: Agent) => a.connected && !a.remoteAction && (a.type === 'api' || ['claude','codex','grok'].includes(a.id))

function percent(d: NonNullable<Brain['download']>) {
  return d.phase === 'complete' ? 100 : Math.min(99, Math.floor(d.received * 100 / Math.max(1, d.total)))
}

export function BrainStatus({ workspace, open }: {workspace: Workspace, open: () => void}) {
  const { brain, settings } = workspace
  const id = settings.brainTier || 'rules'
  const model = brain.tiers.find(t => t.id === id)
  const dl = brain.download
  const failure = model ? brain.error || brain.vcError : ''
  return <button type="button" class="button small truncate min-w-0" title={failure || dl?.error || 'Brain settings'} onClick={open}>
    <span class={'dot ' + (brain.awake ? 'positive' : '')} />
    {names[id]}{model ? ' · ' + model.name.split(' ')[0] + (failure ? ' · Repair' :
      brain.awake ? ' · Awake · ' + Math.round(brain.usedMiB) + ' MiB' :
      brain.verifying ? ' · Verifying' : !model.installed || !brain.runtime ? ' · Download' : ' · Asleep')
      : settings.conductor ? ' · @' + settings.conductor : ''}
    {dl && !dl.done && ' · ' + percent(dl) + '%'}
    {dl?.done && dl.error && (dl.phase === 'paused' ? ' · Resume' : ' · Retry')}
  </button>
}

type Props = {
  brain: Brain, draft: Settings, edit: (s: Partial<Settings>) => void, agents: Agent[], disabled?: boolean
}

function useManager(refresh: () => void | Promise<void>) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [note, setNote] = useState('')
  const active = useRef(false)

  async function run(fn: () => Promise<void>) {
    if (active.current) return
    active.current = true
    setBusy(true)
    setError('')
    setNote('')
    try { await fn() }
    catch (e) { setError(message(e)) }
    finally { active.current = false; setBusy(false) }
  }

  async function manage(action: string, tier?: string) {
    return run(async () => {
      if (action === 'delete' && !await confirm('Delete the ' + names[tier!] + ' model and its partial file? Rules remain available.', { kind: 'warning' })) return
      if (action === 'cancel' && !await confirm('Cancel the transfer and remove its partial downloads?', { kind: 'warning' })) return
      if (action === 'forget') {
        if (!await confirm('Forget this project’s conversation? Run reports and worktrees will remain.', { kind: 'warning' })) return
        await call('brain.forget', { confirmed: true })
        setNote('Conversation cleared.')
      } else if (action === 'vc') {
        await invoke('open_link', { url: 'https://learn.microsoft.com/en-us/cpp/windows/latest-supported-vc-redist?view=msvc-170' })
        setNote('Choose the X64 Visual C++ v14 download on Microsoft’s page. Install it, reopen Orchestrator and choose Repair runtime.')
      } else {
        await call('brain.manage', { action, tier, confirmed: true })
      }
      await refresh()
    })
  }
  return { busy, note, error, run, manage }
}

function Picker({ brain, draft, edit, agents, manager, disabled }: Props & {manager: ReturnType<typeof useManager>}) {
  const current = draft.brainTier || 'rules'
  const choices = agents.filter(eligible)
  const { busy, note, error, manage } = manager
  const dl = brain.download
  const active = dl && !dl.done
  const locked = disabled ? 'Wait for the settings operation to finish' : busy ? 'Wait for the brain operation to finish' : ''
  const reason = locked || (brain.verifying ? 'Checking saved model files' : brain.generating ? 'Wait for inference to finish'
    : active ? 'Pause or cancel the active transfer first' : '')
  const repair = brain.error || dl?.phase === 'failed'
  return <>
    <p class="muted mb-3">{(brain.ramMiB / 1024).toFixed(1)} GiB of system RAM · Suggested starting point · {names[brain.recommended]}.
      {!brain.runtime && ' The first local model also needs a ' + size(brain.runtimeSize) + ' CPU runtime.'}</p>
    {brain.folder && <p class="muted mb-3 break-all">{brain.folder} · {size(brain.free ?? 0)} free</p>}
    <div class="panel divide-y divide-[var(--line)]">
      {['rules', ...brain.tiers.map(t => t.id), 'provider'].map(id => {
        const tier = brain.tiers.find(t => t.id === id)
        const unavailable = id === 'provider' && !choices.length
        const selectionReason = locked || (unavailable ? 'Connect a supported subscription CLI or API model in Agents' : '')
        const missingSpace = tier && tier.needed && brain.free !== undefined && brain.free < tier.needed
        const unavailableDownload = reason || (missingSpace ? 'Free disk space before starting this download' : '')
        const action = tier?.partial && !tier.installed ? 'Resume' : tier?.installed || tier?.present ? 'Repair' : 'Download'
        const hint = tier?.installed ? 'Verify the installed model and download a replacement if damaged' : action + ' ' + names[id]
        return <div key={id} class="setting flex-wrap gap-2">
          <label class="flex items-center gap-3 flex-1" title={selectionReason || names[id]}>
            <input type="radio" name="tier" aria-label={names[id]} checked={current === id} disabled={!!selectionReason} title={selectionReason || names[id]}
              onChange={() => edit({ brainTier: id, conductor: id === 'provider' ? choices[0]?.id : '' })}/>
            <div>
              <h3>{names[id]}{id === brain.recommended && ' · Recommended'}</h3>
              <p>{tier ? tier.name + ' · ' + (tier.installed ? 'Verified' : size(tier.size) + ' download') + ' · ' + tier.ram + ' estimated RAM · ' + tier.context + ' tokens'
                : id === 'rules' ? 'No download. Explicit routing and local report summaries.'
                : 'No download. Sends messages, project names and report excerpts to the selected provider. Charges may apply.'}</p>
              {!!tier?.needed && <p class={missingSpace ? 'warning' : 'muted'}>{size(tier.needed)} disk space needed{missingSpace && ' · insufficient space'}</p>}
            </div>
          </label>
          {tier && <div class="flex gap-2">
            <button type="button" class="button small" aria-label={action + ' ' + names[id]}
              disabled={!!unavailableDownload} title={unavailableDownload || hint}
              onClick={() => manage('download', id)}>{active && dl.tier === id ? percent(dl) + '%' : action}</button>
            {(tier.present || tier.installed || !!tier.partial) && <button type="button" class="button small"
              disabled={!!reason} title={reason || 'Delete ' + names[id]} aria-label={'Delete ' + names[id]}
              onClick={() => manage('delete', id)}>Delete</button>}
          </div>}
        </div>
      })}
      <div class="setting">
        <div><h3>CPU runtime</h3><p>{brain.verifying ? 'Verifying SHA256…' : brain.runtime ? 'Verified' : 'Needs setup'}</p></div>
        <button type="button" class="button small" disabled={!!reason} title={reason || 'Verify and extract the CPU runtime'}
          onClick={() => manage('runtime')}>Repair runtime</button>
      </div>
    </div>
    {current === 'provider' && <label class="field mt-3">Planner
      <select value={draft.conductor} disabled={!!locked || !choices.length} title={locked || (!choices.length ? 'Connect a supported provider in Agents' : 'Select a connected provider')}
        onChange={e => edit({ conductor: e.currentTarget.value })}>
        {choices.map(a => <option key={a.id} value={a.id}>{a.name}</option>)}
      </select>
    </label>}
    {!choices.length && <p class="muted mt-2">Connect a text API, Codex, Claude Code or Grok Build in Agents to use a provider.</p>}
    {dl && dl.phase !== 'cancelled' && <div class="panel p-3 mt-3" role="status">
      <h3>{names[dl.tier] || 'CPU runtime'} · {dl.phase || 'downloading'} · {percent(dl)}%</h3>
      <progress class="w-full" value={percent(dl)} max={100} aria-label="Download progress"/>
      <p class="muted">{size(dl.received)} of {size(dl.total)}{dl.detail ? ' · ' + dl.detail : ''}</p>
      {dl.phase !== 'complete' && <div class="flex gap-2 mt-2">
        {dl.done ? <button class="button small" type="button" disabled={!!reason} title={reason || 'Retry the transfer using any resumable partial file'}
          onClick={() => manage(dl.tier === 'runtime' ? 'runtime' : 'download', dl.tier)}>{dl.phase === 'failed' ? 'Retry' : 'Resume'}</button>
          : <button class="button small" type="button" disabled={!!locked} title={locked || 'Keep the partial download'}
            onClick={() => manage('pause')}>Pause</button>}
        <button class="button small" type="button" disabled={!!locked} title={locked || 'Delete the partial transfer'}
          onClick={() => manage('cancel')}>Cancel download</button>
      </div>}
    </div>}
    {brain.vcError && <div class="mt-3">
      <Notice text={brain.vcError}/>
      <button type="button" class="button small" title={locked || 'View Microsoft Visual C++ guidance'} disabled={!!locked}
        onClick={() => manage('vc')}>Open Microsoft install guide</button>
    </div>}
    {note && <p role="status">{note}</p>}
    {error && <Notice text={error}/>}
    {dl?.error && dl.phase !== 'paused' && <Notice text={dl.error}/>}
    {brain.error && <Notice text={brain.error}/>}
    {repair && brain.logPath && <p class="muted break-all">Diagnostics · {brain.logPath}</p>}
  </>
}

export function BrainSetup({ workspace, refresh, onDismiss }: { workspace: Workspace, refresh: () => void, onDismiss?: () => void }) {
  const { brain, settings, agents } = workspace
  const [draft, setDraft] = useState({ ...settings, brainTier: settings.brainTier || 'rules' })
  const [dismissed, setDismissed] = useState(false)
  const [pending, setPending] = useState('')
  const manager = useManager(refresh)
  const model = brain.tiers.find(t => t.id === draft.brainTier)
  const download = model && (!model.installed || !brain.runtime)
  const downloading = brain.download && !brain.download.done
  const pendingChange = manager.busy ? 'Wait for the brain operation to finish' : undefined
  const blocked = pendingChange || (downloading ? 'Pause or finish the active transfer first' : '')
  const wait = blocked || (model && brain.verifying ? 'Checking downloaded files' : '')
  function finish(skip: boolean) {
    return manager.run(async () => {
      if (!skip && download) {
        await call('brain.manage', { action: 'download', tier: model.id, confirmed: true })
        setPending(model.id)
        refresh()
        return
      }
      await call('settings.save', { brainSetup: true, brainTier: skip ? 'rules' : draft.brainTier, conductor: skip ? '' : draft.conductor })
      refresh()
    })
  }
  useEffect(() => {
    if (pending && pending === draft.brainTier && !download && !wait && brain.download?.phase === 'complete') {
      setPending('')
      void finish(false)
    }
  }, [pending, draft.brainTier, download, wait, brain.download?.phase])
  function dismiss() {
    if (manager.busy) return
    if (downloading) {
      void manager.manage('pause')
      return
    }
    setDismissed(true)
    onDismiss?.()
  }
  if (dismissed) return null
  return <Modal title="Choose how Orchestrator plans tasks" close={dismiss} closeBlocked={pendingChange} wide>
    <div class="dialog-form">
      <Picker brain={brain} draft={draft} agents={agents} manager={manager} edit={s => {
        setPending('')
        setDraft({ ...draft, ...s, brainTier: s.brainTier || draft.brainTier })
      }}/>
      <p class="mt-3">You can change this in Settings. Workers still use their own accounts.</p>
      <div class="flex justify-end gap-2 mt-4">
        <button type="button" class="button" disabled={!!blocked} title={blocked || 'Use rules only'} onClick={() => finish(true)}>Skip</button>
        <button type="button" class="button primary" disabled={!!wait} title={wait || 'Use selected tier'}
          onClick={() => finish(false)}>{download ? 'Download and use' : 'Continue'}</button>
      </div>
    </div>
  </Modal>
}

export function BrainSettings(props: Props & { refresh: () => Promise<void> }) {
  const { draft, edit, refresh, disabled } = props
  const manager = useManager(refresh)
  const controls = [
    ['brainIdle', 'Model idle timeout (seconds)', 10, 3600],
    ['maxIterations', 'Iterations per coding agent', 1, 32],
    ['maxPaidRuns', 'Paid attempts per goal', 0, 128],
    ['maxGoalMinutes', 'Minutes per goal', 1, 1440],
  ] as const
  return <fieldset disabled={disabled || manager.busy} title={disabled ? 'Wait for settings to finish saving' : manager.busy ? 'Wait for the brain operation to finish' : undefined}>
    <h2 class="section-label">Brain</h2>
    <Picker {...props} manager={manager} />
    <div class="panel divide-y divide-[var(--line)] mt-3">
      {controls.map(([key, title, min, max]) => <label class="setting" key={key}><h3>{title}</h3>
        <input type="number" min={min} max={max} required value={draft[key]} onInput={e => edit({ [key]: Number(e.currentTarget.value) })}/>
      </label>)}
      <div class="setting"><p>Chat history stays in this workspace. Clearing it leaves reports intact.</p>
        <button class="button small" type="button" onClick={() => manager.manage('forget')}>Forget conversation</button>
      </div>
    </div>
  </fieldset>
}
