import { AlertTriangle, X } from 'lucide-preact'
import type { ComponentChildren } from 'preact'
import { useEffect, useRef } from 'preact/hooks'
import type { Run } from './client'

export function Modal({ title, close, escape = close, closeBlocked, drawer, wide, children }: {
  title: string, close: () => void, escape?: () => void, closeBlocked?: string, drawer?: boolean, wide?: boolean, children: ComponentChildren
}) {
  const ref = useRef<HTMLDialogElement>(null)
  useEffect(() => {
    const dialog = ref.current!
    dialog.showModal()
    return () => dialog.close()
  }, [])
  return (
    <dialog ref={ref} class={drawer ? 'drawer' : wide ? 'wide' : ''} aria-label={title}
      onCancel={event => { event.preventDefault(); if (!closeBlocked) escape() }}>
      <div class="dialog-title flex items-center justify-between gap-3">
        <h3>{title}</h3>
        <button type="button" class="icon" aria-label="Close" disabled={!!closeBlocked} title={closeBlocked} onClick={close}><X size={18} /></button>
      </div>
      {children}
    </dialog>
  )
}

export function RunStatus({ status }: Pick<Run, 'status'>) {
  return <span class={`status capitalize ${status === 'succeeded' || status === 'running' ? 'positive' : status === 'failed' || status === 'submitted' ? 'warning' : ''}`}>
    <span class="dot" />{status}
  </span>
}

const emblems: Record<string, [string, string]> = {
  codex: ['mint', 'M4 5h16v14H4zM8 9l3 3-3 3m5 0h3'],
  claude: ['peach', 'M5 15l7-11 7 11-7 5zM5 15l7-4 7 4m-7-4v9'],
  gemini: ['blue', 'M11 4 3 12l8 8m2-16 8 8-8 8M8 12h8'],
  opencode: ['slate', 'M4 5h11v11H4zM9 16v3h11V8h-5M7 12h5'],
  aider: ['violet', 'M3 17 12 4l9 13H3zm9-6v9m-5-3 5-6 5 6'],
  agy: ['gold', 'M3 17 12 4l9 13-9-4zM6 20l6-3 6 3'],
  grok: ['sky', 'm4 12 8-8h8v8l-8 8H4zm5 0h6m-3-3v6'],
}

export function Emblem({ id }: { id: string }) {
  const [color, path] = emblems[id] ?? ['slate', 'M5 6h14v12H5zm3 3 3 3-3 3m5 0h3']
  return (
    <span class={`emblem ${color}`} aria-hidden="true">
      <svg viewBox="0 0 24 24" width="23" height="23" fill="none" stroke="currentColor"
        stroke-width="1.6" stroke-linejoin="round" stroke-linecap="round">
        <path d={path} />
      </svg>
    </span>
  )
}

export function Notice({ text, dismiss }: { text: string, dismiss?: () => void }) {
  return (
    <div role="alert" class="notice flex items-start gap-3">
      <AlertTriangle class="shrink-0" size={17} />
      <pre class="flex-1 min-w-0 whitespace-pre-wrap break-words">{text}</pre>
      {dismiss && <button type="button" class="icon" aria-label="Dismiss error" onClick={dismiss}><X size={16} /></button>}
    </div>
  )
}

export function Heading({ title, detail, children }: {
  title: string
  detail: string
  children?: ComponentChildren
}) {
  return (
    <header class="heading flex items-center justify-between gap-4">
      <div>
        <h1>{title}</h1>
        <p>{detail}</p>
      </div>
      <div class="flex gap-2 shrink-0">{children}</div>
    </header>
  )
}
