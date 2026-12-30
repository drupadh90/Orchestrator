import { BrainSettings } from './Brain'
import type { Brain } from './client'
import { Check, Moon, Pencil, Sun } from 'lucide-preact'
import { useState, useEffect, useRef } from 'preact/hooks'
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

}
type Confirm = { action: keyof typeof actions, value: string }

export function Preferences({ brain, settings, commit, agents, editAgent, brand, version, refresh, activeRuns }: {
  brain: Brain, settings: Settings, commit: (s: Settings) => void, agents: Agent[], editAgent: (a: Agent) => void
  brand: string, version: string, refresh: () => Promise<void>, activeRuns: boolean
}) {
  const [draft, setDraft] = useState(settings)
  const previous = useRef(settings)
  useEffect(() => {
    const prior = previous.current
    previous.current = settings
    setDraft(old => ({ ...settings, ...preferenceChanges(prior, old) }))
  }, [settings])
  const [error, setError] = useState('')
  const [saving, setSaving] = useState(false)
  const [saved, setSaved] = useState(false)
  const [confirm, setConfirm] = useState<Confirm>()
  const [status, setStatus] = useState('')
  const [taskError, setTaskError] = useState('')
  const { theme, concurrency, perAgent } = draft
  const changes = preferenceChanges(settings, draft)
  const changed = Object.keys(changes).length !== 0
  const working = saving ? 'Wait for the settings operation to finish' : undefined
  const localDataBlocked = working || (changed ? 'Save your changes first' : undefined)
  const runsBlocked = activeRuns ? 'Finish or stop all active runs first' : undefined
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
    {
      const path = await open(action === 'location'
        ? { directory: true, multiple: false, title: 'Choose workspace data folder' }
        : { filters, multiple: false, title: 'Choose configuration to import' })
      if (path) setConfirm({ action, value: path })
    }
    return ''
  }

  async function apply({ action, value: path }: Confirm) {
    setConfirm(undefined)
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
        <button class="button primary" type="submit" disabled={saving || !changed}
          title={working || (!changed ? 'No unsaved settings' : undefined)}>
          {saved && <Check size={15} />}
          {saving ? 'Saving…' : saved ? 'Saved' : 'Save changes'}
        </button>
      </Heading>
      {error && <Notice text={error} dismiss={() => setError('')} />}
      <BrainSettings disabled={saving} brain={brain} draft={draft} edit={edit} agents={agents} refresh={refresh} />
      <h2 class="section-label">Workspace</h2>
      <fieldset class="panel divide-y divide-[var(--line)]" disabled={saving} title={working}>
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
      <fieldset class="panel divide-y divide-[var(--line)]" disabled={saving || changed} title={localDataBlocked}>
        <div class="setting">
          <div class="min-w-0"><h3>Data folder</h3><code class="file-path">{settings.dataDir}</code></div>
          <button type="button" class="button small" disabled={activeRuns} title={localDataBlocked || runsBlocked}
            onClick={() => perform(() => prepare('location'))}>Switch folder</button>
        </div>
        <div class="setting">
          <div>
            <h3>Configuration</h3>
            <p>Exports exclude API keys and environment values. Check your command templates for sensitive information.</p>
          </div>
          <div class="flex gap-2">
            <button type="button" class="button small" onClick={() => perform(() => prepare('export'))}>Export</button>
            <button type="button" class="button small" disabled={activeRuns} title={localDataBlocked || runsBlocked} onClick={() => perform(() => prepare('import'))}>Import</button>
          </div>
        </div>
      </fieldset>
      <div class="setting panel">
        <div><h3>{brand} {version}</h3><p>Updates are installed manually from GitHub Releases.</p></div>
        <div class="flex gap-2">
          <button type="button" class="button small" disabled={saving} title={working} onClick={() => perform(async () => {
            const tag = await invoke<string>('latest_version')
            return tag === 'v' + version ? 'You have the latest release.' : 'Latest public release ' + tag + ' · Installed v' + version
          })}>Check for updates</button>
          <button type="button" class="button small" onClick={() => invoke('open_link', { url: 'https://github.com/drupadh90/Orchestrator/releases/latest' }).catch(e => setTaskError(message(e)))}>View releases</button>
        </div>
      </div>
      <div class="setting panel mt-3">
        <div><h3>3D building quality</h3><p>Auto adjusts detail and resolution to this device.</p></div>
        <select aria-label="Building quality" defaultValue={localStorage.getItem('quality') || 'Auto'} onChange={e => localStorage.setItem('quality',e.currentTarget.value)}>
          {['Auto','Low','Balanced','Performance','2D'].map(value => <option key={value}>{value}</option>)}
        </select>
      </div>
      {changed && <p class="mt-3">Save your settings to use these controls.</p>}
      {activeRuns && <p class="mt-3">Finish or stop all runs before switching folders or importing settings.</p>}
      {status && <p class="mt-3 break-all" role="status">{status}</p>}
      {taskError && <div class="mt-3"><Notice text={taskError} dismiss={() => setTaskError('')} /></div>}
      {confirm && <Modal title={actions[confirm.action].title + '?'} close={() => setConfirm(undefined)}>
        <div class="dialog-form">
          <code class="file-path">{confirm.value}</code>
          <p class="mt-4">{actions[confirm.action].body}</p>
          <div class="flex gap-2 mt-6 justify-end">
            <button class="button" type="button" onClick={() => setConfirm(undefined)}>Cancel</button>
            <button class="button primary" type="button" disabled={saving || activeRuns} title={working || runsBlocked}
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
            <button class="button small" type="button" disabled={agent.id.startsWith('!') || agent.kind === 'acp' || agent.kind === 'mcp' || agent.managed}
              title={agent.id.startsWith('!') ? 'Correct the adapter JSON and rescan' : agent.managed ? 'Manage this installation in Agents'
                : agent.kind === 'acp' || agent.kind === 'mcp' ? 'Protocol commands are defined in the adapter manifest' : undefined}
              aria-label={'Edit ' + agent.name} onClick={() => editAgent(agent)}>
              <Pencil size={13} />Edit
            </button>
          </div>)}
      </div>
    </form>
  )
}
