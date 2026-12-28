import { listen } from '@tauri-apps/api/event'
import { open, confirm } from '@tauri-apps/plugin-dialog'
import { ArrowUp, Bot, FolderPlus, FolderOpen, Paperclip, Terminal, UserRound, X, GitBranch } from 'lucide-preact'
import { useEffect, useRef, useState } from 'preact/hooks'
import { active, address, call, combinePaths, message, type Workspace, type Project, type ChatReply, type Run } from './client'
import { Emblem, Modal, Notice, RunStatus } from './ui'
import mark from './mark.svg'

export function Chat({ workspace, project, show, agents, add, refresh }: {
  workspace: Workspace, project?: Project, show: (run: Run) => void,
  agents: () => void, add: () => void, refresh: () => void
}) {
  const [prompt, setPrompt] = useState('')
  const [refs, setRefs] = useState<string[]>([])
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [reply, setReply] = useState<ChatReply>()
  const [parallel, setParallel] = useState(false)
  const [stream, setStream] = useState('')
  const [chosen, setChosen] = useState('')
  const text = useRef<HTMLTextAreaElement>(null)
  const feed = useRef<HTMLDivElement>(null)
  const connected = workspace.agents.filter(a => a.connected)
  const messages = workspace.messages ?? []
  const pending = workspace.runs.filter(r => active(r) && r.project === project?.path)
  const last = messages.at(-1)
  const path = project?.path ?? ''
  const ready = Boolean(project && (connected.length || workspace.settings.brainTier !== 'rules'))
  useEffect(() => {
    if (feed.current) feed.current.scrollTop = feed.current.scrollHeight
  }, [last?.text, messages.length, reply?.text, stream])
  useEffect(() => {
    const stop = listen<{text: string}>('brain.token', ({ payload }) => setStream(s => s + payload.text))
    return () => { void stop.then(off => off()) }
  }, [])
  useEffect(() => {
    if (!messages.length) setReply(undefined)
  }, [messages.length])
  async function attach(directory: boolean) {
    try {
      const files = await open({ directory, multiple: true, title: directory ? 'Reference folders' : 'Reference files and images' })
      if (files) setRefs(prev => combinePaths(prev, files))
    } catch (e) {
      setError(message(e))
    }
  }
  function edit(value: string) {
    setPrompt(value)
    setError('')
    setReply(undefined)
    setChosen('')
  }
  async function send(agent = '', confirmed = false, command = prompt, planToken?: string) {
    if (!command.trim() || busy || !project) return
    setBusy(true)
    setStream('')
    setError('')
    setChosen(agent)
    try {
      const payload = { prompt: command.trim(), project: path, refs, agent: agent || undefined, confirmInPlace: confirmed, planToken, parallel }
      let result = await call<ChatReply>('chat', payload)
      if (result.kind === 'remote') {
        if (!await confirm(result.text, { title: 'Confirm remote task', kind: 'warning', okLabel: 'Send task' })) return
        result = await call<ChatReply>('chat', { ...payload, remoteToken: result.token })
        if (result.kind === 'remote') throw new Error('The target changed. Review and send again.')
      }
      setParallel(false)
      setReply(result)
      if (result.kind === 'summary' || result.kind === 'runs') {
        setPrompt('')
        setRefs([])
        setChosen('')
        refresh()
      }
    } catch (e) {
      setError(message(e))
      setReply(undefined)
    } finally {
      setBusy(false)
      requestAnimationFrame(() => text.current?.focus())
    }
  }

  return (
    <div class="chat">
      <div ref={feed} class="chat-feed">
        {!messages.length && <section class="welcome">
          <img src={mark} width={45} height={45} alt="" />
          <h1>{ready ? 'What should your agents work on?' : !connected.length ? 'Connect your first agent' : 'Choose a project'}</h1>
          <p>{ready ? 'Ask a question, address an agent or describe a goal with a check.'
            : !connected.length ? 'Run a connection test to verify your coding tool.'
            : 'Open a Git repository to give each agent its own working copy.'}</p>
          {!ready &&
            <button class="button primary" onClick={!connected.length ? agents : add}>
              {!connected.length ? <Bot size={16} /> : <FolderPlus size={16} />}
              {!connected.length ? 'Manage agents' : 'Add project'}
            </button>}
          {ready && <div class="flex flex-wrap gap-2 justify-center">
            {['Review the latest commit', 'Explain this codebase', 'Summarise reports'].map(example =>
              <button class="button" key={example} onClick={() => { edit(example); text.current?.focus() }}>{example}</button>)}
          </div>}
        </section>}
        {messages.map((entry, i) => (
          <article class="chat-message" key={i}>
            {entry.role === 'user' ? <UserRound size={18} class="muted" /> : <img src={mark} width={20} alt="" />}
            <div class="min-w-0">
              <h3>{entry.role === 'user' ? 'You' : 'Orchestrator'}</h3>
              <div class="chat-text">{entry.text}</div>
              {entry.runs?.map(id => {
                const run = workspace.runs.find(r => r.id === id)
                return run ? <button key={id} class="run-row panel mt-2" onClick={() => show(run)}>
                  <Emblem id={run.agent} />
                  <strong>@{run.agent}</strong>
                  <code class="file-path truncate flex-1">{run.branch || run.id}</code>
                  <RunStatus status={run.status} /><Terminal class="muted" size={15} />
                </button> : <code key={id} class="file-path block">Run {id}</code>
              })}
            </div>
          </article>
        ))}
        {busy && stream && <div aria-live="polite" class="chat-text panel p-4">{stream}</div>}
        {reply?.kind === 'summary' && last?.text !== reply.text &&
          <div class="chat-text panel p-4">{reply.text}</div>}
      </div>
      {reply?.kind === 'plan' && <Modal title="Review plan" close={() => !busy && setReply(undefined)} wide>
        <div class="dialog-form">
          <div class="panel p-4 chat-text max-h-[48vh] overflow-auto">{reply.text}</div>
          {reply.parallel && <label class="flex items-center gap-2 mt-3">
            <input type="checkbox" class="compare-box" checked={parallel} onChange={e => setParallel(e.currentTarget.checked)}/>
            Allow parallel agents for this goal within the queue limits. This uses more memory.
          </label>}
          <p class="mt-3">Review all tasks and checks. Workers can incur provider charges. Merging still needs your approval.</p>
          <div class="flex justify-end gap-2 mt-4">
            <button class="button" disabled={busy} onClick={() => setReply(undefined)}>Cancel</button>
            <button class="button primary" disabled={busy} onClick={() => send(chosen, false, prompt, reply.token)}>Approve and run</button>
          </div>
        </div>
      </Modal>}
      {reply?.kind === 'propose' && <Modal title="Review suggested task" close={() => !busy && setReply(undefined)}>
        <div class="dialog-form">
          <h3 class="mint">@{reply.agent}</h3>
          <div class="panel my-4 p-4 chat-text max-h-[36vh] overflow-auto">{reply.task}</div>
          <p>{refs.length > 0 && 'The attached paths will be included. '}Check this wording before sending it to the suggested agent.</p>
          <div class="flex justify-end gap-2 mt-6">
            <button class="button" disabled={busy} onClick={() => setReply(undefined)}>Cancel</button>
            <button class="button" disabled={busy} onClick={() => edit('@' + reply.agent + ' ' + reply.task)}>Edit task</button>
            <button class="button primary" disabled={busy} onClick={() => {
              const command = '@' + reply.agent + ' ' + reply.task
              setPrompt(command)
              void send('', false, command)
            }}>Send to @{reply.agent}</button>
          </div>
        </div>
      </Modal>}
      {reply?.kind === 'confirm' && <Modal title="Confirm in-place run" close={() => setReply(undefined)}>
        <div class="dialog-form">
          <div class="chat-text warning">{reply.text}</div>
          <p class="my-3">Your project files can change directly. No isolated Git worktree will be created.</p>
          <code class="file-path">{path}</code>
          <div class="flex justify-end gap-2 mt-6">
            <button class="button" disabled={busy} onClick={() => setReply(undefined)}>Cancel</button>
            <button class="button primary" disabled={busy} onClick={() => send(chosen, true)}>Run in place</button>
          </div>
        </div>
      </Modal>}
      {error && <Notice text={error} dismiss={() => setError('')} />}
      {reply?.kind === 'pick' ? <div class="panel mb-3 p-4">
        <h3>{reply.text || 'Which agent should handle this?'}</h3>
        <div class="flex flex-wrap gap-2 mt-3">
          {(reply.agents || connected.map(a => a.id)).map(id =>
            <button class="button" disabled={busy} key={id} onClick={() => send(id)}>@{id}</button>)}
          {!connected.length && <button class="button" onClick={agents}>Manage agents</button>}
          <button class="button" onClick={() => setReply(undefined)}>Cancel</button>
        </div>
      </div> : <div class="quick-picks flex items-center gap-2">
        {connected.map(a =>
          <button key={a.id} class="target" disabled={busy} onClick={() => {
            edit(address(prompt, a.id))
            text.current?.focus()
          }}><span class="dot positive" />@{a.id}</button>)}
        {!!connected.length && <button class="target" disabled={busy} onClick={() => {
          edit(address(prompt, 'all'))
          text.current?.focus()
        }}>@all</button>}
        {!!pending.length && <button class="target ml-auto" onClick={() => show(pending[0])}>{pending.length} active</button>}
      </div>}
      <div class="composer">
        {!!workspace.settings.conductor && <p class="flex items-center gap-2 px-1 mb-2 truncate">
          <span class="dot positive" />Provider · @{workspace.settings.conductor} receives prompts, history and report excerpts
        </p>}
        <textarea ref={text} rows={2} aria-label="Task" placeholder={project ? 'Describe a task, mention @agent or start with Goal: …' : 'Choose a project to start…'}
          value={prompt} disabled={!project || busy} onInput={e => edit(e.currentTarget.value)}
          onKeyDown={e => {
            if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) {
              e.preventDefault()
              void send()
            }
          }} />
        {!!refs.length && <div class="flex flex-wrap gap-2 max-h-24 overflow-auto mb-2">
          {refs.map(file => <button key={file} disabled={busy} class="button small max-w-full"
            title={'Remove ' + file} onClick={() => setRefs(refs.filter(p => p !== file))}>
            <span class="truncate">{file.split(/[\\/]/).at(-1)}</span><X size={13} />
          </button>)}
        </div>}
        <div class="flex gap-1 items-center">
          <button class="icon" disabled={!project || busy} title="Attach files or images" aria-label="Attach files or images" onClick={() => attach(false)}><Paperclip size={17} /></button>
          <button class="icon" disabled={!project || busy} title="Attach folders" aria-label="Attach folders" onClick={() => attach(true)}><FolderOpen size={17} /></button>
          <span class="ml-2 muted text-xs truncate">{refs.length ? 'Reference paths will be included in the prompt' : 'Shift + Enter for a new line'}</span>
          {project?.git && <span class="ml-auto flex items-center gap-1 muted text-xs truncate"><GitBranch size={13} />{project.branch}</span>}
          <button class={'button primary ' + (project?.git ? 'ml-3' : 'ml-auto')} disabled={busy || !prompt.trim() || !project}
            onClick={() => send()}>{busy ? 'Sending…' : 'Send'} <ArrowUp size={16} /></button>
        </div>
      </div>
    </div>
  )
}
