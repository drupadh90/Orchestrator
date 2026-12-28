import { invoke } from '@tauri-apps/api/core'
import { getName, getVersion } from '@tauri-apps/api/app'
import { listen } from '@tauri-apps/api/event'
import { open } from '@tauri-apps/plugin-dialog'
import { Activity, Bot, ChevronRight, Cpu, LoaderCircle, Settings2, ShieldCheck, FolderGit2, FolderPlus, MessagesSquare, GitBranch, Inbox, History } from 'lucide-preact'
import { render } from 'preact'
import { lazy, Suspense } from 'preact/compat'
import { useEffect, useState, useRef } from 'preact/hooks'
import { BrainSetup, BrainStatus } from './Brain'
import type { Brain, Download } from './client'
import { Agents } from './Agents'
import { Preferences } from './Preferences'
import { type Workspace, type Stats, type Agent, type Run, active, call, message } from './client'
import { Projects } from './Projects'
import { Palette } from './Palette'
import { Chat } from './Chat'
import { EditAgent } from './EditAgent'
import { EditModel } from './EditModel'
import { RunDrawer, RunList } from './Runs'
import { Notice } from './ui'
import mark from './mark.svg'
import './style.css'

const Reports = lazy(() => import('./Reports').then(module => ({ default: module.Reports })))
const pages = { Chat: MessagesSquare, Runs: Activity, Reports: Inbox, Projects: FolderGit2, Agents: Bot, History, Settings: Settings2 }
type Page = keyof typeof pages

function Footer() {
  const [stats, setStats] = useState<Stats>()
  useEffect(() => {
    const stop = listen<Stats>('stats', event => setStats(event.payload))
    return () => { void stop.then(unlisten => unlisten()) }
  }, [])

  return (
    <footer class="flex items-center gap-5">
      <span class="flex items-center gap-2"><ShieldCheck size={14} /> Local workspace</span>
      <span class="flex items-center gap-2 ml-auto">
        <Cpu size={14} /> App {stats ? Math.round(stats.app) + ' MB' : '—'}
      </span>
      {stats && Object.entries(stats.runs).map(([id, ram]) =>
        <span key={id} class="flex items-center gap-2"><Activity size={14} /> {id} {Math.round(ram)} MB</span>)}
    </footer>
  )
}

// Request a lower cache budget while waiting for input. Keep the webview
// alive for progress events and restore the default on real interaction.
function useWindowActivity() {
  useEffect(() => {
    let idle = false
    let timeout: number
    function change(value: boolean) {
      if (idle === value) return
      idle = value
      void invoke('window_idle', { idle }).catch(() => {})
    }
    function rest() {
      window.clearTimeout(timeout)
      change(true)
    }
    function act() {
      change(false)
      window.clearTimeout(timeout)
      timeout = window.setTimeout(rest, 15000)
    }
    const events = ['pointerdown', 'wheel', 'keydown', 'focus'] as const
    events.forEach(name => window.addEventListener(name, act, { passive: true }))
    window.addEventListener('blur', rest)
    timeout = window.setTimeout(rest, 1500)
    return () => {
      window.clearTimeout(timeout)
      events.forEach(name => window.removeEventListener(name, act))
      window.removeEventListener('blur', rest)
    }
  }, [])
}

function App() {
  useWindowActivity()
  const [brand, setBrand] = useState('')
  const [version, setVersion] = useState('')
  const [page, setPage] = useState<Page>('Chat')
  const [workspace, setWorkspace] = useState<Workspace>()
  const [scanning, setScanning] = useState(true)
  const [error, setError] = useState('')
  const [editor, setEditor] = useState<Agent | 'api' | null | undefined>()
  const [drawer, setDrawer] = useState<Run>()
  const runs = workspace?.runs || []
  const pending = runs.filter(active).length
  const reportCount = workspace?.reports.filter(r => !r.test && r.disposition === 'open').length || 0
  const [switching, setSwitching] = useState(false)
  const [commands, setCommands] = useState(false)
  const project = workspace?.projects.find(p => p.path === workspace.settings.project)
  const initial = useRef(true)
  const serial = useRef(0)
  async function choose(path?: string) {
    setSwitching(true)
    setError('')
    try {
      if (!path) {
        const folder = await open({ directory: true, title: 'Add local project' })
        if (!folder) return
        await call('project.add', { path: folder })
      } else if (path !== project?.path) {
        await call('settings.save', { project: path })
      }
      await refresh(false)
      setPage('Chat')
    } catch (e) {
      setError(message(e))
    } finally {
      setSwitching(false)
    }
  }

  const refreshTimer = useRef<number | undefined>(undefined)
  // A single transition can update selection, runs and messages at once.
  // Collapse those notifications before rescanning every project's Git state.
  function scheduleRefresh() {
    window.clearTimeout(refreshTimer.current)
    refreshTimer.current = window.setTimeout(() => void refresh(false), 70)
  }
  async function refresh(rescan: boolean) {
    window.clearTimeout(refreshTimer.current)
    const token = ++serial.current
    if (initial.current || rescan) {
      setError('')
      setScanning(true)
    }
    try {
      const data = await call<Workspace>('bootstrap', { rescan })
      if (token !== serial.current) return
      if (initial.current && !data.projects.length && !data.agents.some(a => a.connected)) setPage('Agents')
      initial.current = false
      setWorkspace(data)
    } catch (e) {
      if (token === serial.current) setError(message(e))
    } finally {
      if (token === serial.current) setScanning(false)
    }
  }

  useEffect(() => {
    void getName().then(name => {
      setBrand(name)
      document.title = name
    })
    void getVersion().then(setVersion)
    const state = listen<Brain>('brain.state', ({ payload }) =>
      setWorkspace(w => w && ({ ...w, brain: payload })))
    const progress = listen<Download>('brain.progress', ({ payload }) =>
      setWorkspace(w => w && ({ ...w, brain: { ...w.brain, download: payload } })))
    const stop = listen('changed', scheduleRefresh)
    const stopError = listen<string>('stop-error', event => setError(event.payload))
    void refresh(false)
    return () => {
      window.clearTimeout(refreshTimer.current)
      void stop.then(unlisten => unlisten())
      void stopError.then(unlisten => unlisten())
      void state.then(off => off())
      void progress.then(off => off())
    }
  }, [])

  useEffect(() => {
    function shortcut(e: KeyboardEvent) {
      if (!workspace || e.isComposing || e.defaultPrevented || e.repeat) return
      if (e.ctrlKey && e.key.toLowerCase() === 'k') {
        e.preventDefault()
        if (!document.querySelector('dialog[open]') || commands) setCommands(!commands)
      }
      // Native dialogs handle Esc themselves. Never stop an arbitrary run.
      if (e.key !== 'Escape' || document.querySelector('dialog[open]')) return
      if (e.target instanceof HTMLInputElement || e.target instanceof HTMLSelectElement) return
      const running = runs.filter(run => run.status === 'running')
      if (running.length === 1) {
        e.preventDefault()
        setDrawer(running[0])
        if (running[0].disconnectOnly) return
        void call('run.stop', { id: running[0].id }).catch(err => setError(message(err)))
      } else if (running.length > 1) setPage('Runs')
    }
    window.addEventListener('keydown', shortcut)
    return () => window.removeEventListener('keydown', shortcut)
  }, [commands, workspace])

  function navigate(name: Page) {
    setPage(name)
    if (name === 'Chat') requestAnimationFrame(() => document.querySelector<HTMLTextAreaElement>('.composer textarea')?.focus())
  }
  const PageIcon = pages[page]
  return (
    <div class="shell" data-theme={workspace?.settings.theme || 'dark'}>
      <aside>
        <div class="brand flex items-center gap-2.5">
          <img src={mark} width={29} height={29} alt="" />
          {brand}
        </div>
        {workspace && <div class="project-control">
          <h2>Project</h2>
          {workspace.projects.length > 0 ? <select aria-label="Current project" title={project?.path} value={project?.path || ''}
            disabled={switching} onChange={e => choose(e.currentTarget.value)}>
            {!project && <option value="">Choose project</option>}
            {workspace.projects.map(p => <option value={p.path} key={p.path}>{p.name}</option>)}
            <option value="">+ Add project…</option>
          </select> : <button class="button w-full" disabled={switching} onClick={() => choose()}>
            <FolderPlus size={15} /> Add project
          </button>}
        </div>}
        <nav aria-label="Workspace" class="flex flex-col flex-1">
          {(Object.keys(pages) as Page[]).map(name => {
            const Icon = pages[name]
            return (
              <button key={name} class={name === 'Settings' ? 'mt-auto' : ''}
                onClick={() => navigate(name)} aria-current={name === page ? 'page' : undefined}>
                <Icon size={17} />
                {name}
                {name === 'Runs' && pending > 0 && <span class="ml-auto positive">{pending}</span>}
                {name === 'Reports' && reportCount > 0 && <span class="ml-auto muted">{reportCount}</span>}
              </button>
            )
          })}
        </nav>
      </aside>
      <div class="topbar flex items-center gap-3">
        <span class="muted truncate">{project?.name || 'Workspace'}</span>
        <ChevronRight size={14} class="muted" />
        <PageIcon size={16} />
        <span>{page}</span>
        {workspace && page === 'Chat' && <BrainStatus workspace={workspace} open={() => navigate('Settings')} />}
        <div class="ml-auto flex items-center gap-4 min-w-0">
          {project && <button class="flex items-center gap-2 text-sm muted min-w-0" title="View project details"
            onClick={() => setPage('Projects')}>
            <GitBranch size={15} class="shrink-0" />
            <code class="truncate">{project.branch || (project.git ? 'Detached HEAD' : 'No Git')}</code>
            {project.git && <span class={project.dirty ? 'warning' : 'positive'}>{project.dirty ? 'Dirty' : 'Clean'}</span>}
          </button>}
          <button class="button small" disabled={!workspace} aria-keyshortcuts="Control+k" onClick={() => setCommands(true)}>
            Commands <kbd>Ctrl K</kbd>
          </button>
          <span class="version">{version && 'v' + version}</span>
        </div>
      </div>
      <main class={page === 'Chat' ? 'flex flex-col' : ''}>
        {error && <div class="page w-full">
          <Notice text={error} dismiss={workspace && (() => setError(''))} />
          <button class="button" onClick={() => refresh(true)}>Retry connection</button>
        </div>}
        {!workspace && scanning &&
          <div role="status" class="loading flex items-center justify-center gap-3">
            <LoaderCircle size={19} class="animate-spin" /> Detecting installed agents…
          </div>}
        {workspace && <div hidden={page !== 'Chat'} class="flex-1 min-h-0">
          <Chat key={workspace.settings.dataDir + '/' + (project?.path || '')} workspace={workspace} project={project} show={setDrawer}
            agents={() => setPage('Agents')} add={() => choose()} refresh={scheduleRefresh} />
        </div>}
        {workspace && (page === 'Chat' ? null
          : page === 'Projects' ? <Projects projects={workspace.projects} selected={project}
              busy={switching || scanning} choose={choose} add={() => choose()} refresh={() => refresh(true)} />
          : page === 'Agents'
          ? <Agents agents={workspace.agents} runs={runs} edit={setEditor} scanning={scanning}
              addProject={() => choose()} chat={() => navigate('Chat')} hasProject={!!project}
              show={run => { setDrawer(run); scheduleRefresh() }} scan={() => refresh(true)} />
          : page === 'Runs' ? <RunList runs={runs} show={setDrawer} />
          : page === 'Reports' || page === 'History' ? <Suspense fallback={<p class="page">Opening reports…</p>}>
              <Reports key={page} history={page === 'History'} workspace={workspace} show={setDrawer} refresh={scheduleRefresh} />
            </Suspense>
          : <Preferences key={workspace.settings.dataDir} brain={workspace.brain} settings={workspace.settings} agents={workspace.agents} editAgent={setEditor}
              brand={brand} version={version} activeRuns={pending > 0} refresh={() => refresh(false)}
              commit={settings => setWorkspace(current => current && ({ ...current, settings }))} />)}
      </main>
      {workspace && !workspace.settings.brainSetup && <BrainSetup workspace={workspace} refresh={scheduleRefresh} />}
      {commands && workspace && <Palette close={() => setCommands(false)} commands={[
        ...(Object.keys(pages) as Page[]).map(title => ({ title, section: 'Page', perform: () => navigate(title) })),
        { title: 'Add project', section: 'Action', perform: () => void choose() },
        { title: 'Add custom agent', section: 'Action', perform: () => setEditor(null) },
        { title: 'Add API model', section: 'Action', perform: () => setEditor('api') },
        { title: 'Rescan PATH', section: 'Action', perform: () => { navigate('Agents'); void refresh(true) } },
        ...workspace.projects.map(item => ({ title: item.name + ' · ' + item.path, section: 'Project', perform: () => void choose(item.path) })),
        ...runs.filter(active).map(run => ({ title: '@' + run.agent + ' · ' + run.task, section: 'Run', perform: () => setDrawer(run) })),
      ]} />}
      {editor !== undefined && (editor === 'api' || editor?.type === 'api'
        ? <EditModel agent={editor === 'api' ? null : editor} close={() => setEditor(undefined)} saved={scheduleRefresh} />
        : <EditAgent agent={editor} close={() => setEditor(undefined)} saved={scheduleRefresh} />)}
      {drawer && <RunDrawer key={drawer.id} run={runs.find(r => r.id === drawer.id) ?? drawer} close={() => setDrawer(undefined)} />}
      <Footer />
    </div>
  )
}

render(<App />, document.getElementById('app')!)
