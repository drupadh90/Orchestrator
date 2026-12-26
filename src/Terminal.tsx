import { listen } from '@tauri-apps/api/event'
import { useEffect, useLayoutEffect, useRef, useState } from 'preact/hooks'
import { ArrowDown } from 'lucide-preact'
import { type Run, active, call, message } from './client'
import { TerminalBuffer } from './buffer'

const row = 19
export function Terminal({ run }: { run: Run }) {
  const ref = useRef<HTMLDivElement>(null)
  const [lines, setLines] = useState<string[]>([])
  const [top, setTop] = useState(0)
  const [height, setHeight] = useState(400)
  const [follow, setFollow] = useState(true)
  const [info, setInfo] = useState('Reading log…')
  const live = active(run)
  useEffect(() => {
    const observer = new ResizeObserver(([entry]) => setHeight(entry.contentRect.height))
    observer.observe(ref.current!)
    return () => observer.disconnect()
  }, [])
  useEffect(() => {
    let disposed = false
    let stop: (() => void) | undefined
    const tail = new TerminalBuffer()
    // Reload the disk tail on completion so short-lived runs and late subscribers
    // always see the final output. Only one active viewport subscribes to live data.
    async function start() {
      let seen = false
      if (live) {
        stop = await listen<{id: string, text: string}>('output', ({ payload }) => {
          if (!disposed && payload.id === run.id) {
            seen = true
            setInfo('')
            setLines(tail.append(payload.text))
          }
        })
        if (disposed) return stop()
      }
      const log = await call<string>('run.log', { id: run.id })
      if (!disposed && !seen) {
        setLines(tail.append(log))
        setInfo(log ? '' : live ? 'Waiting for output…' : 'No terminal output.')
      }
    }
    void start().catch(e => { if (!disposed) setInfo(message(e)) })
    return () => { disposed = true; stop?.() }
  }, [run.id, live])
  useLayoutEffect(() => {
    if (follow) ref.current!.scrollTop = ref.current!.scrollHeight
  }, [lines, follow, height])
  const first = Math.max(0, Math.floor(top / row) - 6)
  const last = Math.ceil((top + height) / row) + 6
  return (
    <div class="terminal relative flex-1 min-h-0">
      <div ref={ref} class="absolute inset-0 overflow-auto" tabIndex={0} role="region" aria-label="Terminal output"
        onScroll={({ currentTarget: el }) => {
          setTop(el.scrollTop)
          setFollow(el.scrollHeight - el.scrollTop - el.clientHeight < row)
        }}>
        {info && <p class="p-3">{info}</p>}
        <div style={{height: lines.length * row}}>
          <pre style={{paddingTop: first * row, lineHeight: row + 'px'}}>{lines.slice(first, last).join('\n')}</pre>
        </div>
      </div>
      {!follow && <button class="button small absolute right-5 bottom-4" onClick={() => setFollow(true)}>
        <ArrowDown size={13} />Latest
      </button>}
    </div>
  )
}
