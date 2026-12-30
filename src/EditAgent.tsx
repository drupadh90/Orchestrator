import { Plus, Trash2 } from 'lucide-preact'
import { useState } from 'preact/hooks'
import { type Agent, call, message } from './client'
import { Modal, Notice } from './ui'

export function EditAgent({ agent, close, saved }: {
  agent: Agent | null, close: () => void, saved: () => void
}) {
  const [name, setName] = useState(agent?.name ?? '')
  const [template, setTemplate] = useState(agent?.template ?? '')
  const [env, setEnv] = useState<[string, string][]>([])
  const [replace, setReplace] = useState(!agent)
  const [error, setError] = useState('')
  const [saving, setSaving] = useState(false)
  const savingReason = saving ? 'Wait for the agent to finish saving' : undefined
  function update(index: number, key: string, value: string) {
    const copy = env.slice()
    copy[index] = [key, value]
    setEnv(copy)
  }
  async function save(event: Event) {
    event.preventDefault()
    if (saving) return
    if (!template.includes('{prompt}')) return setError('Include {prompt} in the command template.')
    if (new Set(env.map(([key]) => key.toUpperCase())).size !== env.length) return setError('Each variable must have a unique name.')
    setSaving(true)
    setError('')
    try {
      await call('agent.save', { id: agent?.id, name: name.trim(), template: template.trim(), env: replace ? Object.fromEntries(env) : undefined })
      saved()
      close()
    } catch (e) {
      setError(message(e))
    } finally {
      setSaving(false)
    }
  }
  return (
    <Modal title={agent ? 'Edit ' + agent.name : 'Add custom agent'} close={close} closeBlocked={savingReason}>
      <form class="dialog-form" onSubmit={save}>
        {error && <Notice text={error} />}
        <fieldset disabled={saving} title={savingReason}>
        <label class="field">Agent name
          <input required value={name} readOnly={agent?.type === 'cli'} placeholder="My local agent"
            onInput={e => setName(e.currentTarget.value)} />
        </label>
        <label class="field">Command template
          <textarea required value={template} spellcheck={false} rows={2} class="font-mono"
            placeholder={'my-agent --dir "{cwd}" --message "{prompt}"'} onInput={e => setTemplate(e.currentTarget.value)} />
          <p>Use <code>{'{prompt}'}</code> for the task and optionally <code>{'{cwd}'}</code> for the working folder. Quote paths with spaces. Only run commands you trust. Local processes may see prompts and paths on the command line.</p>
        </label>
        {agent && <label class="flex items-center gap-2 mt-4 text-sm">
          <input type="checkbox" checked={replace} onChange={e => setReplace(e.currentTarget.checked)} />
          Replace existing environment variables
        </label>}
        {!replace ? <p>Stored values are hidden and will be kept.</p> : <>
        <div class="flex items-center justify-between">
          <h3>Environment variables</h3>
          <button type="button" class="button small" onClick={() => setEnv([...env, ['', '']])}><Plus size={14} />Add variable</button>
        </div>
        <p>Allowed names are CI, NO_COLOR, FORCE_COLOR, LANG, LC_ALL, TZ and TERM. Plain text only. Leave empty to remove all variables.</p>
        {env.map(([key, value], i) =>
          <div key={i} class="flex gap-2 items-center mt-3">
            <input class="min-w-0 w-2/5" aria-label={'Variable ' + (i + 1)} placeholder="CI" required
              pattern="CI|NO_COLOR|FORCE_COLOR|LANG|LC_ALL|TZ|TERM" title="Use one of the allowed names above" value={key} onInput={e => update(i, e.currentTarget.value, value)} />
            <input class="min-w-0 flex-1" aria-label={'Value ' + (i + 1)} placeholder="Value" value={value}
              onInput={e => update(i, key, e.currentTarget.value)} />
            <button class="icon" type="button" aria-label={'Remove variable ' + (i + 1)}
              onClick={() => setEnv(env.filter((_, j) => j !== i))}><Trash2 size={15} /></button>
          </div>)}
        </>}
        <div class="flex justify-end gap-2 mt-6">
          <button class="button" type="button" onClick={close}>Cancel</button>
          <button class="button primary" title={saving ? "Saving changes…" : !name.trim() ? "Enter an agent name" : undefined} disabled={saving || !name.trim()}>{saving ? 'Saving…' : 'Save agent'}</button>
        </div>
        </fieldset>
      </form>
    </Modal>
  )
}
