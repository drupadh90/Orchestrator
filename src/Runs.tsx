import { confirm } from '@tauri-apps/plugin-dialog'
import { lazy, Suspense } from 'preact/compat'
import { useEffect, useState } from 'preact/hooks'
import { Square, TerminalSquare } from 'lucide-preact'
import { type Run, active, elapsed, call, message } from './client'
import { Modal, Notice, RunStatus, Emblem, Heading } from './ui'

const Terminal = lazy(() => import('./Terminal').then(module => ({ default: module.Terminal })))

function Clock({ run }: { run: Run }) {
  const [now, setNow] = useState(() => Date.now() / 1000)
  useEffect(() => {
    if (run.status !== 'running') return
    const timer = setInterval(() => setNow(Date.now() / 1000), 1000)
    return () => clearInterval(timer)
  }, [run.status])
  return <code class="muted">{run.started ? elapsed((run.finished ?? now) - run.started) : 'Queued'}</code>
}

export function RunDrawer({ run, close }: { run: Run, close: () => void }) {
  const [error, setError] = useState('')
  const [stopping, setStopping] = useState(false)
  const [changing, setChanging] = useState(false)
  const waiting = changing ? 'Wait for the goal to update' : stopping
    ? run.disconnectOnly && run.status === 'running' ? 'Disconnecting from the worker' : 'Waiting for the worker to stop'
    : undefined
  async function pause() {
    if (changing) return
    setChanging(true)
    try { await call('goal.control', { id: run.id, action: run.goal?.phase === 'paused' ? 'resume' : 'pause' }) }
    catch (e) { setError(message(e)) }
    finally { setChanging(false) }
  }
  async function stop() {
    if (stopping) return
    setStopping(true)
    try {
      const disconnect = run.disconnectOnly && run.status === 'running'
      if (!await confirm(disconnect ? 'Stop watching this run? The provider may continue processing it.' : 'Stop this run and any remaining iterations?', { title: '@' + run.agent, kind:'warning', okLabel: disconnect ? 'Disconnect' : 'Stop run' })) {
        setStopping(false)
        return
      }
      await call('run.stop', { id: run.id })
    } catch (e) {
      setError(message(e))
      setStopping(false)
    }
  }
  return (
    <Modal title={`@${run.agent}   /   ${run.test ? 'Connection test' : 'Run details'}`} close={close}
      drawer>
      <div class="drawer-content">
        <div class="flex items-center gap-4">
          <RunStatus status={run.status} />
          <Clock run={run} />
          {active(run) && run.goal && <button type="button" class="button small"
            disabled={!!waiting} title={waiting} onClick={pause}>
            {run.goal.phase === 'paused' ? 'Resume' : 'Pause'}
          </button>}
          {active(run) && <button class="button small ml-auto" disabled={!!waiting} title={waiting} onClick={stop}>
            <Square size={12} />{run.disconnectOnly && run.status === 'running' ? (stopping ? 'Disconnecting…' : 'Disconnect') : (stopping ? 'Stopping…' : 'Stop')}
          </button>}
        </div>
        {run.disconnectOnly && <p class="warning">{run.submissionOnly ? 'Submission only.' : 'Waiting for a reply through the bridge.'} Disconnecting cannot cancel a task the service received. Check its status with the provider.</p>}
        {run.goal && <p class="muted">Iteration {run.goal.iteration} · {run.goal.phase} · {run.goal.criteria.join(' · ')}</p>}
        <div class="run-task">{run.task}</div>
        {run.cwd && <code class="file-path">{run.cwd}</code>}
        {run.branch && <code class="file-path">{run.branch}</code>}
        {(error || run.error) && <Notice text={error || run.error} />}
        <div class="flex gap-2 items-center muted text-xs">
          <TerminalSquare size={15} />Read-only log<span class="ml-auto">Last 2,000 lines</span>
        </div>
        <Suspense fallback={<p>Opening terminal…</p>}><Terminal run={run} /></Suspense>
      </div>
    </Modal>
  )
}

export function RunList({ runs, show }: { runs: Run[], show: (run: Run) => void }) {
  const [filter, setFilter] = useState('All')
  const pending = runs.filter(active)
  const visible = filter === 'Active' ? pending : filter === 'Finished' ? runs.filter(run => !active(run)) : runs
  return (
    <div class="page">
      <Heading title="Runs" detail={`${pending.filter(r => r.status === 'running').length} running · ${pending.filter(r => r.status === 'queued').length} queued`}>
        <div class="segmented" role="group" aria-label="Filter runs">
          {['All', 'Active', 'Finished'].map(label =>
            <button key={label} onClick={() => setFilter(label)} aria-pressed={filter === label}>{label}</button>)}
        </div>
      </Heading>
      <div class="panel divide-y divide-[var(--line)]">
        {visible.map(run => <button class="run-row" key={run.id} onClick={() => show(run)}>
          <Emblem id={run.agent} />
          <div class="min-w-0 flex-1">
            <h3 class="truncate">{run.test ? 'Connection test' : run.task}</h3>
            <p class="truncate">@{run.agent} {run.started && ' · ' + new Date(run.started * 1000).toLocaleString()}</p>
          </div>
          <RunStatus status={run.status} />
        </button>)}
        {!runs.length && <p class="p-5">No runs yet. Test an installed agent to start.</p>}
        {!!runs.length && !visible.length && <p class="p-5">No {filter.toLowerCase()} runs.</p>}
      </div>
    </div>
  )
}
