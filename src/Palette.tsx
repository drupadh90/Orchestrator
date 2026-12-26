import { useEffect, useRef, useState } from 'preact/hooks'
import { ArrowDown, ArrowUp, CornerDownLeft, Search } from 'lucide-preact'
import { Modal } from './ui'
import { type Command, matchingCommands, moveCursor } from './shortcuts'

export function Palette({ commands, close }: { commands: Command[], close: () => void }) {
  const [query, setQuery] = useState('')
  const [index, setIndex] = useState(0)
  const input = useRef<HTMLInputElement>(null)
  const options = matchingCommands(commands, query)
  const current = Math.min(options.length - 1, index)
  useEffect(() => {
    const frame = requestAnimationFrame(() => input.current?.focus())
    return () => cancelAnimationFrame(frame)
  }, [])
  useEffect(() => {
    document.getElementById('command-' + current)?.scrollIntoView({ block: 'nearest' })
  }, [current, query])
  function pick(item?: Command) {
    if (!item) return
    close()
    item.perform()
  }

  return <Modal title="Commands" close={close}>
    <div class="p-4">
      <label class="flex items-center gap-3">
        <Search size={18} class="muted" />
        <input ref={input} class="min-w-0 flex-1" role="combobox" autoComplete="off"
          aria-label="Search commands" placeholder="Find a page, project or active run" value={query}
          aria-controls="command-list" aria-expanded="true" aria-activedescendant={current >= 0 ? 'command-' + current : undefined}
          onInput={e => { setQuery(e.currentTarget.value); setIndex(0) }}
          onKeyDown={e => {
            if (e.isComposing) return
            if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
              e.preventDefault()
              setIndex(moveCursor(current, options.length, e.key === 'ArrowDown' ? 1 : -1))
            } else if (e.key === 'Enter') {
              e.preventDefault()
              pick(options[current])
            }
          }} />
      </label>
      <div role="listbox" id="command-list" aria-label="Commands" class="my-3 max-h-[44vh] overflow-auto">
        {options.map((item, i) =>
          <div role="option" key={i} aria-selected={current === i} class="command-option flex items-center gap-3"
            id={'command-' + i} onMouseDown={e => e.preventDefault()} onClick={() => pick(item)}>
            <span class="truncate flex-1">{item.title}</span>
            <span class="text-xs muted">{item.section}</span>
          </div>)}
        {!options.length && <p role="status" class="p-4 text-center">No matching commands</p>}
      </div>
      <div class="flex gap-2 items-center muted text-xs">
        <ArrowUp size={13} /><ArrowDown size={13} />Choose
        <CornerDownLeft class="ml-2" size={13} />Open
        <kbd class="ml-auto">Esc</kbd>Close
      </div>
    </div>
  </Modal>
}
