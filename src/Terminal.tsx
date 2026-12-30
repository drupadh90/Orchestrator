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
    // Events can race the first read, be coalesced, or arrive out of order.
    // Replace the entire bounded window from one authoritative disk read.
    let dirty = false, reading = false, timer = 0, position = ''
    function invalidate() {
      dirty = true
      if (!reading && !timer && !disposed) timer = window.setTimeout(snapshot, 95)
    }
    async function snapshot() {
      timer = 0
      dirty = false
      reading = true
      try {
        const log = await call<{text:string, offset:number, end:number, attempt:string}>('run.log', { id: run.id, window:true })
        if (disposed) return
        const next = [log.attempt, log.offset, log.end].join('/')
        if (position !== next) setLines(new TerminalBuffer().append(log.text))
        position = next
        setInfo(log.text ? '' : live ? 'Waiting for output…' : 'No terminal output.')
      } catch (e) {
        if (!disposed) setInfo(message(e))
      } finally {
        reading = false
        if (dirty) invalidate()
      }
    }
    if (live) void listen<{id:string}>('output', ({payload}) => {
      if (payload.id === run.id) invalidate()
    }).then(off => { if (disposed) off(); else { stop = off; invalidate() } }).catch(e => setInfo(message(e)))
    invalidate()
    const poll = live ? window.setInterval(invalidate, 3000) : 0
    return () => { disposed = true; clearTimeout(timer); clearInterval(poll); stop?.() }
  }, [run.id, live, run.goal?.iteration])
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
