import { useState, useEffect } from 'preact/hooks'
import { RefreshCw } from 'lucide-preact'
import { call, elapsed, message, type Report, type ReviewData } from './client'
import { Emblem, Modal, Notice, RunStatus } from './ui'
import { diffClass, reviewActions, type Action } from './reviewActions'

const reviewPending = 'Wait for the current review action to finish'
const captions = {
  merge: 'Merge changes', keep: 'Keep this one', discard: 'Discard', push: 'Push branch'
}
const descriptions = {
  merge: 'Merge this run into the local project. This changes the checked-out branch.',
  keep: 'Merge this version into the local project and archive all other versions of this task, including any outside this comparison.',
  discard: 'Remove the isolated worktree, including uncommitted edits. The Git branch stays. This cannot be undone here.',
  push: 'Publish the run branch and its changes to the project’s origin remote. Other people with access may see the code.',
}

function ReviewColumn({ report, comparison, lock, setLock, done }: {
  report: Report, comparison: boolean, lock: boolean, setLock: (locked: boolean) => void, done: (result: string) => void
}) {
  const [data, setData] = useState<ReviewData>()
  const [confirm, setConfirm] = useState<Action>()
  const [retry, setRetry] = useState(0)
  const [error, setError] = useState('')
  useEffect(() => {
    let disposed = false
    setError('')
    setData(undefined)
    call<ReviewData>('report.diff', { id: report.id })
      .then(d => { if (!disposed) setData(d) })
      .catch(e => { if (!disposed) setError(message(e)) })
    return () => { disposed = true }
  }, [report.id, retry])
  const truncated = (data?.diff.length || 0) > 240000
  async function approve() {
    if (truncated || !confirm || !data || lock || !reviewActions(data, comparison).includes(confirm)) return
    setLock(true)
    try {
      const result = await call<string>('report.action', {
        id: report.id, token: data.token, action: confirm, confirmed: true
      })
      done(result)
    } catch (e) {
      setConfirm(undefined)
      setError(message(e))
      setData(undefined)
    } finally {
      setLock(false)
    }
  }
  return (
    <section class="review-column">
      <div class="flex items-center gap-3">
        <Emblem id={report.agent} />
        <strong class="truncate">@{report.agent}</strong>
        <RunStatus status={report.status} />
        <code class="ml-auto muted text-sm">{elapsed(report.duration)}</code>
        <button class="icon" onClick={() => setRetry(retry + 1)} disabled={lock || (!error && !data)}
          title={lock ? reviewPending : !error && !data ? 'Reading changes…' : 'Reload diff'} aria-label={'Reload diff for ' + report.agent}><RefreshCw size={15} /></button>
      </div>
      <div class="review-context">
        <div class="chat-text">{report.summary || 'No summary recorded.'}</div>
        {report.tests && <pre class="mt-2">{report.tests}</pre>}
        {report.stat && <pre class="mt-2">{report.stat}</pre>}
      </div>
      {error && <Notice text={error} />}
      {!error && !data && <p role="status">Reading changes…</p>}
      {data && <>
        <pre aria-label={'Full diff for ' + report.agent} tabIndex={0} class="diff">
          {truncated ? data.diff.slice(0,240000) + "\n… Preview limited to 240,000 characters. Review the entire change in Git before taking action." : data.diff.length > 100000 || data.diff.split('\n', 1801).length > 1800
            ? data.diff
            : data.diff ? data.diff.split('\n').map((line, i) =>
                <span key={i} class={diffClass(line)}>{line}{'\n'}</span>)
              : 'No changes recorded.'}
        </pre>
        <div class="flex items-center flex-wrap gap-2">
          {!truncated && reviewActions(data, comparison).map(action =>
            <button key={action} class={'button ' + (action === 'merge' || action === 'keep' ? 'primary' : action)}
              disabled={lock} title={lock ? reviewPending : undefined} onClick={() => setConfirm(action)}>{captions[action]}</button>)}
          {!reviewActions(data, comparison).length && <p>No actions available for this run.</p>}
        </div>
      </>}
      {confirm && <Modal title={captions[confirm] + '?'} close={() => setConfirm(undefined)} closeBlocked={lock ? reviewPending : undefined}>
        <div class="dialog-form">
          <h3>@{report.agent} · {report.id}</h3>
          <code class="file-path">{report.project}</code>
          <div class="my-4">{descriptions[confirm]}</div>
          <div class="flex justify-end gap-2">
            <button class="button" disabled={lock} title={lock ? reviewPending : undefined} onClick={() => setConfirm(undefined)}>Cancel</button>
            <button class={'button ' + (confirm === 'discard' ? 'discard' : 'primary')} disabled={lock} title={lock ? reviewPending : undefined}
              onClick={approve}>{lock ? 'Working…' : 'Confirm ' + captions[confirm].toLowerCase()}</button>
          </div>
        </div>
      </Modal>}
    </section>
  )
}

export function Review({ reports, close, done }: {
  reports: Report[], close: () => void, done: (result: string) => void
}) {
  const [lock, setLock] = useState(false)
  const compare = reports.length > 1
  return (
    <Modal title={compare ? 'Compare versions' : 'Review changes'} wide close={close} closeBlocked={lock ? reviewPending : undefined}>
      <div class="review-heading">
        <h3 class="truncate" title={reports[0].task}>{reports[0].task}</h3>
        <code class="file-path">{reports[0].project}</code>
      </div>
      <div class="review-grid">
        {reports.map(report => <ReviewColumn report={report} key={report.id} comparison={compare}
          lock={lock} setLock={setLock} done={done} />)}
      </div>
    </Modal>
  )
}
