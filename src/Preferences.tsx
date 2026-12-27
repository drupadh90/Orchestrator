import { Check, Moon, Pencil, Sun } from 'lucide-preact'
import { useState } from 'preact/hooks'
import { invoke } from '@tauri-apps/api/core'
import { open, save as saveFile } from '@tauri-apps/plugin-dialog'
import { call, type Agent, type Settings, message, preferenceChanges } from './client'
import { Heading, Modal, Notice } from './ui'

const actions = {
  import: {
    title: 'Import configuration',
    body: 'Import only files you trust. Imported templates can run programs on your computer the next time you test or use an agent. Review the commands before running them.'
  },
  location: {
    title: 'Switch data folder',
    body: 'This opens a separate workspace. Existing projects, settings and reports stay in the current folder. No files will move. Choose only a folder you trust.'
  },
  update: {
    title: 'Install update',
    body: 'The app will download and verify the update. Save your work first. Installation may close the app.'
  },
}
type Confirm = { action: keyof typeof actions, value: string }

export function Preferences({ settings, commit, agents, editAgent, brand, version, refresh, activeRuns }: {
  settings: Settings, commit: (s: Settings) => void, agents: Agent[], editAgent: (a: Agent) => void
  brand: string, version: string, refresh: () => Promise<void>, activeRuns: boolean
}) {
  const [draft, setDraft] = useState(settings)
  const [error, setError] = useState('')
  const [saving, setSaving] = useState(false)
  const [saved, setSaved] = useState(false)
  const [confirm, setConfirm] = useState<Confirm>()
  const [status, setStatus] = useState('')
  const [taskError, setTaskError] = useState('')
  const { theme, concurrency, perAgent, conductor } = draft
  const models = agents.filter(a => a.type === 'api' && !a.remoteAction && a.connected)
  const changes = preferenceChanges(settings, draft)
  const changed = Object.keys(changes).length !== 0
  const filters = [{ name: 'JSON configuration', extensions: ['json'] }]

  async function perform(job: () => Promise<string>) {
    setSaving(true)
    setTaskError('')
    setStatus('Working…')
    try {
      setStatus(await job())
    } catch (e) {
      setStatus('')
      setTaskError(message(e))
    } finally {
      setSaving(false)
    }
  }

  async function prepare(action: Confirm['action'] | 'export') {
    if (action === 'export') {
      const path = await saveFile({ filters, defaultPath: brand + '-config.json' })
      if (!path) return ''
      await call('config.export', { path })
      return 'Exported to ' + path
    }
    if (action === 'update') {
      const latest = await invoke<string | null>('check_update')
      if (!latest) return 'You have the latest version.'
      setConfirm({ action, value: brand + ' ' + latest })
    } else {
      const path = await open(action === 'location'
        ? { directory: true, multiple: false, title: 'Choose workspace data folder' }
        : { filters, multiple: false, title: 'Choose configuration to import' })
      if (path) setConfirm({ action, value: path })
    }
    return ''
  }

  async function apply({ action, value: path }: Confirm) {
    setConfirm(undefined)
    if (action === 'update') {
      await invoke('install_update')
      return 'Update installed. Restart the app to complete setup.'
    }
    if (action === 'location') {
      const next = await call<Settings>('settings.location', { path })
      commit(next)
      setDraft(next)
    } else {
      await call('config.import', { path, confirmed: true })
      const workspace = await call<{settings: Settings}>('bootstrap')
      setDraft(workspace.settings)
    }
    setSaved(false)
    await refresh()
    return action === 'location' ? 'Workspace switched.' : 'Configuration imported. Review your agent commands before testing.'
  }

  function edit(fields: Partial<Settings>) {
    setDraft({ ...draft, ...fields })
    setSaved(false)
  }
  async function save(event: Event) {
    event.preventDefault()
    setSaving(true)
    setError('')
    try {
      const next = await call<Settings>('settings.save', changes)
      setDraft(next)
      commit(next)
      setSaved(true)
    } catch (e) {
      setError(message(e))
    } finally {
      setSaving(false)
    }
  }

  return (
    <form class="page" onSubmit={save}>
      <Heading title="Settings" detail="Preferences are stored on this computer.">
        <button class="button primary" type="submit" disabled={saving || !changed}>
          {saved && <Check size={15} />}
          {saving ? 'Saving…' : saved ? 'Saved' : 'Save changes'}
        </button>
      </Heading>
      {error && <Notice text={error} dismiss={() => setError('')} />}
      <h2 class="section-label">Workspace</h2>
      <fieldset class="panel divide-y divide-[var(--line)]" disabled={saving}>
        <label class="setting">
          <div>
            <h3>Smart Mode</h3>
            <p>Ask a conductor to suggest agents for ambiguous tasks and summarise reports. You approve suggested tasks before they run.</p>
            {conductor ? <p class="warning">The conductor receives ambiguous messages and report excerpts, which may contain code or private paths.</p>
              : <p>{models.length ? 'Choose a model to turn this on.' : 'Add and test an API model in Agents to enable this.'}</p>}
          </div>
          <select aria-label="Smart Mode conductor" class="max-w-56 shrink-0" value={conductor}
            disabled={!models.length && !conductor} onChange={e => edit({ conductor: e.currentTarget.value })}>
            <option value="">Off · Local rules</option>
            {conductor && !models.some(a => a.id === conductor) && <option value={conductor} disabled>Retest @{conductor}</option>}
            {models.map(agent => <option key={agent.id} value={agent.id}>{agent.name}</option>)}
          </select>
        </label>
        <div class="setting">
          <h3>Theme</h3>
          <div class="segmented" role="group" aria-label="Theme">
            {(['dark', 'light'] as const).map(mode =>
              <button key={mode} type="button" aria-pressed={theme === mode} onClick={() => edit({ theme: mode })}>
                {mode === 'dark' ? <Moon size={15} /> : <Sun size={15} />} {mode === 'dark' ? 'Dark' : 'Light'}
              </button>)}
          </div>
        </div>
        <label class="setting">
          <div><h3>Concurrent runs</h3><p>Maximum number of runs across all agents.</p></div>
          <input type="number" min={1} max={16} required value={concurrency || ''}
            onInput={event => edit({ concurrency: Number(event.currentTarget.value) })} />
        </label>
        <label class="setting">
          <div><h3>Runs per agent</h3><p>The total limit still applies.</p></div>
          <input type="number" min={1} max={16} required value={perAgent || ''}
            onInput={event => edit({ perAgent: Number(event.currentTarget.value) })} />
        </label>
      </fieldset>
      <h2 class="section-label">Local data and updates</h2>
      <fieldset class="panel divide-y divide-[var(--line)]" disabled={saving || changed}>
        <div class="setting">
          <div class="min-w-0"><h3>Data folder</h3><code class="file-path">{settings.dataDir}</code></div>
          <button type="button" class="button small" disabled={activeRuns}
            onClick={() => perform(() => prepare('location'))}>Switch folder</button>
        </div>
        <div class="setting">
          <div>
            <h3>Configuration</h3>
            <p>Exports exclude API keys and environment values. Check your command templates for sensitive information.</p>
          </div>
          <div class="flex gap-2">
            <button type="button" class="button small" onClick={() => perform(() => prepare('export'))}>Export</button>
            <button type="button" class="button small" disabled={activeRuns} onClick={() => perform(() => prepare('import'))}>Import</button>
          </div>
        </div>
        <div class="setting">
          <div><h3>{brand} {version}</h3><p>Check for a signed release on request.</p></div>
          <button type="button" class="button small" disabled={activeRuns}
            onClick={() => perform(() => prepare('update'))}>Check for updates</button>
        </div>
      </fieldset>
      {changed && <p class="mt-3">Save your settings to use these controls.</p>}
      {activeRuns && <p class="mt-3">Finish or stop all runs before switching folders, importing or installing an update.</p>}
      {status && <p class="mt-3 break-all" role="status">{status}</p>}
      {taskError && <div class="mt-3"><Notice text={taskError} dismiss={() => setTaskError('')} /></div>}
      {confirm && <Modal title={actions[confirm.action].title + '?'} close={() => setConfirm(undefined)}>
        <div class="dialog-form">
          <code class="file-path">{confirm.value}</code>
          <p class="mt-4">{actions[confirm.action].body}</p>
          <div class="flex gap-2 mt-6 justify-end">
            <button class="button" type="button" onClick={() => setConfirm(undefined)}>Cancel</button>
            <button class="button primary" type="button" disabled={saving || activeRuns}
              onClick={() => perform(() => apply(confirm))}>{actions[confirm.action].title}</button>
          </div>
        </div>
      </Modal>}
      <h2 class="section-label">Agent commands</h2>
      <div class="panel divide-y divide-[var(--line)]">
        {agents.filter(a => a.type !== 'api').map(agent =>
          <div key={agent.id} class="setting">
            <div class="min-w-0">
              <h3>{agent.name}</h3>
              <code class="file-path">{agent.template}</code>
            </div>
            <button class="button small" type="button" disabled={agent.id.startsWith('!') || agent.kind === 'acp' || agent.kind === 'mcp'} aria-label={'Edit ' + agent.name} onClick={() => editAgent(agent)}>
              <Pencil size={13} />Edit
            </button>
          </div>)}
      </div>
    </form>
  )
}
