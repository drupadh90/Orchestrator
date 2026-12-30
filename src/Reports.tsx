import { useEffect, useState } from 'preact/hooks'
import { CheckCircle2, ChevronDown, ChevronLeft, ChevronRight, FileDiff, GitCompareArrows, Inbox, NotebookText, Search, TerminalSquare } from 'lucide-preact'
import { call, message, elapsed, type Workspace, type Run, type Report, type HistoryData } from './client'
import { comparable } from './reviewActions'
import { Review } from './Review'
import { Emblem, Heading, Modal, Notice, RunStatus } from './ui'

function Digest({ close, smart }: { close: () => void, smart: boolean }) {
  const [error, setError] = useState('')
  const [summary, setSummary] = useState('')
  const [retry, setRetry] = useState(0)
  useEffect(() => {
    let disposed = false
    setError('')
    call<string>('reports.summary')
      .then(result => { if (!disposed) setSummary(result || 'No reports yet.') })
      .catch(e => { if (!disposed) setError(message(e)) })
    return () => { disposed = true }
  }, [retry])
  return (
    <Modal drawer title="Combined summary" close={close}>
      <div class="drawer-content">
        <h2 class="muted">{smart ? 'Provider-assisted digest' : 'Local digest'} · All projects</h2>
        {error && <div>
          <Notice text={error} />
          <button class="button" onClick={() => setRetry(retry + 1)}>Try again</button>
        </div>}
        {!error && !summary && <p role="status">Reading reports…</p>}
        <div class="chat-text">{summary}</div>
      </div>
    </Modal>
  )
}

function ReportRow({ report, run, selected, select, review, show }: {
  report: Report, run?: Run, selected: Report[], select: (rows: Report[]) => void,
  review: (reports: Report[]) => void, show: (run: Run) => void
}) {
  const checked = selected.some(row => row.id === report.id)
  const allowed = comparable(selected, report)
  return (
    <article class={'report ' + (checked ? 'chosen' : '')}>
      <header class="flex items-center gap-3">
        {!report.test && <input type="checkbox" class="compare-box" aria-label={'Compare ' + report.agent + ' ' + report.id}
          disabled={!allowed} checked={checked}
          title={allowed ? 'Select for comparison' : 'Choose runs from the same task'}
          onChange={() => select(checked ? selected.filter(r => r.id !== report.id) : [...selected, report])} />}
        <Emblem id={report.agent} />
        <div class="min-w-0 flex-1">
          <h3 class="truncate" title={report.task}>{report.test ? 'Connection test' : report.task}</h3>
          <p class="truncate">
            @{report.agent}
            {report.project && ' · ' + report.project.split(/[\\/]/).at(-1)}
            {' · ' + new Date(report.finished * 1000).toLocaleString() + ' · ' + elapsed(report.duration)}
          </p>
        </div>
        {report.disposition !== 'open' && <span class="muted text-sm capitalize">{report.disposition}</span>}
        <RunStatus status={report.status} />
      </header>
      <div class={report.test ? 'pl-14' : 'report-body'}>
        <details>
          <summary title="Expand report">
            <span class="truncate">{report.summary || 'No final summary recorded.'}</span>
            <ChevronDown size={15} class="shrink-0" />
          </summary>
          <div class="report-details">
            <div class="chat-text">{report.summary}</div>
            {report.project && <code class="file-path">{report.project}</code>}
            {run?.branch && <code class="file-path">{run.branch}</code>}
            <h2 class="muted">Test output</h2>
            <pre>{report.tests || 'No test result recorded.'}</pre>
            {!report.test && <>
              <h2 class="muted">Changed files</h2>
              <pre>{report.files.join('\n') || 'No files recorded.'}</pre>
              {report.stat && <pre>{report.stat}</pre>}
            </>}
          </div>
        </details>
        <div class="flex gap-2 items-center mt-3">
          {!report.test && <span class="muted text-sm mr-auto">
            {report.files.length} {report.files.length === 1 ? 'file' : 'files'} changed
          </span>}
          {run && <button class="button small" onClick={() => show(run)}><TerminalSquare size={14} />Log</button>}
          {!report.test && <button class="button small" onClick={() => review([report])}><FileDiff size={14} />Review diff</button>}
        </div>
      </div>
    </article>
  )
}

export function Reports({ workspace, show, history, refresh }: {
  workspace: Workspace, show: (run: Run) => void, history: boolean, refresh: () => void
}) {
  const [filter, setFilter] = useState('Tasks')
  const [query, setQuery] = useState('')
  const [offset, setOffset] = useState(0)
  const [page, setPage] = useState<HistoryData>()
  const [selected, setSelected] = useState<Report[]>([])
  const [review, setReview] = useState<Report[]>([])
  const [digest, setDigest] = useState(false)
  const [feedback, setFeedback] = useState('')
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(history)
  const [retry, setRetry] = useState(0)
  useEffect(() => {
    let disposed = false
    setLoading(true)
    setError('')
    const timer = window.setTimeout(async () => {
      try {
        const result = await call<HistoryData>(history ? 'history' : 'reports.page', { query, offset, filter })
        if (!disposed) {
          setPage(result)
          setSelected(old => result.reports.filter(row => old.some(r => r.id === row.id)))
        }
      } catch (e) {
        if (!disposed) setError(message(e))
      } finally {
        if (!disposed) setLoading(false)
      }
    }, query ? 225 : 0)
    return () => { disposed = true; window.clearTimeout(timer) }
  }, [query, offset, retry, history, filter, workspace.runs])
  const reports = page?.reports || []
  const runs = page?.runs || []
  const unreported = history ? runs.filter(r => !reports.some(row => row.id === r.id)) : []
  const size = runs.length
  return (
    <div class="page">
      <Heading title={history ? 'History' : 'Reports'}
        detail={history ? 'Search tasks, runs and reports across all projects.' : 'Recent results across all projects. Select runs of one task to compare.'}>
        {!history && <button class="button primary" onClick={() => setDigest(true)}>
          <NotebookText size={16} /> Summarise all reports
        </button>}
      </Heading>
      {history && <label class="search flex items-center gap-2 mb-4">
        <Search size={16} class="muted" />
        <input class="flex-1 min-w-0" type="search" value={query} placeholder="Search all history" aria-label="Search all history"
          onInput={e => { setQuery(e.currentTarget.value); setSelected([]); setOffset(0) }} />
      </label>}
      <div class="comparison-bar flex items-center gap-2">
        {!history && <div class="segmented" role="group" aria-label="Report category">
          {['Tasks', 'Archive', 'Tests'].map(category =>
            <button key={category} aria-pressed={filter === category} onClick={() => {
              setOffset(0)
              setFilter(category)
              setSelected([])
            }}>{category}</button>)}
        </div>}
        {<div class="flex items-center gap-2">
          <button class="icon" aria-label="Previous page" disabled={loading || !offset}
            title={loading ? 'Loading reports…' : !offset ? 'Already on the first page' : 'Previous page'}
            onClick={() => setOffset(Math.max(0, offset - 40))}><ChevronLeft size={16} /></button>
          <span class="muted text-sm">{size ? `${offset + 1}–${offset + size}` : '0 results'}</span>
          <button class="icon" aria-label="Next page" disabled={loading || !page?.more}
            title={loading ? 'Loading reports…' : !page?.more ? 'No more reports' : 'Next page'}
            onClick={() => setOffset(offset + 40)}><ChevronRight size={16} /></button>
        </div>}
        <div class="ml-auto flex items-center gap-2">
          {!!selected.length && <button class="button small" onClick={() => setSelected([])}>Clear</button>}
          {(history || filter !== 'Tests') && <button class="button" disabled={selected.length < 2}
              title={selected.length < 2 ? 'Select at least two runs from the same task' : 'Compare selected runs'}
            onClick={() => setReview(selected)}><GitCompareArrows size={15} />Compare{selected.length > 0 ? ' (' + selected.length + ')' : ''}</button>}
        </div>
      </div>
      {feedback && <div role="status" class="flex items-center gap-2 positive mb-4"><CheckCircle2 size={16} />{feedback}</div>}
      {error && <div><Notice text={error} /><button class="button" onClick={() => setRetry(retry + 1)}>Retry search</button></div>}
      {loading && <p role="status">Searching history…</p>}
      {!loading && !error && <div class="panel divide-y divide-[var(--line)]">
        {!reports.length && !unreported.length && <div class="flex flex-col items-center text-center gap-3 py-12 px-5">
          <Inbox class="muted" size={30} />
          <h3>{history ? 'No matching runs' : filter === 'Tasks' ? 'No open reports' : 'Nothing here yet'}</h3>
          <p>{history ? 'Try an agent name, a task or a run ID.' : filter === 'Tasks' ? 'A report appears when a coding run finishes.' :
            filter === 'Archive' ? 'Reviewed runs appear here.' : 'Test an agent to see its connection report.'}</p>
        </div>}
        {unreported.map(run => <button class="run-row" key={run.id} onClick={() => show(run)}>
          <Emblem id={run.agent} />
          <h3 class="flex-1 truncate">{run.task}</h3>
          <RunStatus status={run.status} />
        </button>)}
        {reports.map(report => <ReportRow key={report.id} report={report}
          run={runs.find(r => r.id === report.id)} selected={selected} select={setSelected} review={setReview} show={show} />)}
      </div>}
      {digest && <Digest close={() => setDigest(false)} smart={workspace.agents.some(a => a.id === workspace.settings.conductor && a.type === 'api' && a.connected)} />}
      {!!review.length && <Review reports={review} close={() => setReview([])} done={result => {
        setReview([])
        setSelected([])
        setFeedback(result)
        setRetry(retry + 1)
        refresh()
      }} />}
    </div>
  )
}
