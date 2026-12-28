import { invoke } from '@tauri-apps/api/core'
import { useEffect, useRef, useState } from 'preact/hooks'
import { KeyRound } from 'lucide-preact'
import { type Agent, type Provider, call, message, providers } from './client'
import { Modal, Notice } from './ui'

export function EditModel({ agent, close, saved }: {
  agent: Agent | null, close: () => void, saved: () => void
}) {
  const [id, setId] = useState(agent?.id)
  const [name, setName] = useState(agent?.name ?? '')
  const [provider, setProvider] = useState<Provider>(agent?.provider ?? 'openai')
  const [model, setModel] = useState(agent?.model ?? '')
  const [stored, setStored] = useState(false)
  const [checking, setChecking] = useState(!!agent && provider !== 'ollama' && !provider.endsWith('-local'))
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')
  const [remove, setRemove] = useState(false)
  const input = useRef<HTMLInputElement>(null)
  const local = provider === 'ollama' || provider.endsWith('-local')
  const cloud = provider === 'jules' || provider === 'copilot-cloud'
  const endpoint = provider.startsWith('compatible') || provider.startsWith('webhook') ||
    provider.startsWith('mcp-') || provider === 'suparagent' || provider === 'chatgpt-dots' || provider === 'grok-bot'
  const moved = endpoint && !!agent && model.split('|')[0].trim() !== agent.model?.split('|')[0].trim()
  const action = cloud || (endpoint && !provider.startsWith('compatible'))
  const hint = provider === 'chatgpt-dots' ? 'HTTPS bridge URL ending in /ask' : provider === 'grok-bot' ? 'Routine webhook URL' : cloud ? 'owner/repository@branch' : provider.startsWith('compatible') ? 'Base URL | model ID'
    : provider.startsWith('mcp-') ? 'Endpoint URL | tool name' : endpoint ? 'Endpoint URL'
    : local ? 'Model name from ollama list' : 'Exact model ID from your provider'

  useEffect(() => {
    if (!agent || local) return
    void invoke<boolean>('has_key', { id: agent.credentialId ?? agent.id, provider }).then(setStored)
      .catch(e => setError(message(e))).finally(() => setChecking(false))
  }, [])

  async function save(event: Event) {
    event.preventDefault()
    if (saving || checking) return
    const secret = input.current?.value.trim()
    if (!local && moved && (remove || !secret)) return setError('Enter a new key for this endpoint. Saved keys stay bound to their previous address.')
    if (!remove && !local && !stored && !secret) return setError('Enter an API key to connect this provider.')
    setSaving(true)
    setError('')
    try {
      const record = await call<Agent>('agent.save', {
        id, type: 'api', name: name.trim(), provider, model: model.trim()
      })
      // Retain the assigned id on a partial save so retrying never creates a second agent.
      setId(record.id)
      saved()
      if (!local && (remove || secret)) {
        const target = { id: record.credentialId ?? record.id, provider }
        try {
          if (remove) await invoke('remove_key', target)
          else await invoke('store_key', { ...target, key: secret })
        } catch {
          setError('The model was saved, but Windows could not update its key. Check Credential Manager and try again.')
          return
        }
      }
      close()
    } catch (e) {
      setError(message(e))
    } finally {
      if (input.current) input.current.value = ''
      setSaving(false)
    }
  }

  return <Modal title={agent ? 'Edit API model' : 'Add API model'} close={() => !saving && close()}>
    <form class="dialog-form" onSubmit={save} autoComplete="off">
      {error && <Notice text={error} />}
      <fieldset disabled={saving || checking}>
        <label class="field">Provider
          <select value={provider} disabled={!!id} onChange={event => {
            setProvider(event.currentTarget.value as Provider)
            if (input.current) input.current.value = ''
            setModel('')
          }}>
            {Object.entries(providers).map(([key, label]) => <option value={key} key={key}>{label}</option>)}
          </select>
        </label>
        <label class="field">Agent name
          <input required value={name} maxLength={80} placeholder="Code reviewer" onInput={e => setName(e.currentTarget.value)} />
          {id && <p>Address this agent as <code>@{id}</code>.</p>}
        </label>
        <label class="field">{cloud || endpoint ? hint : 'Model ID'}
          <input required value={model} spellcheck={false} class="font-mono" onInput={e => setModel(e.currentTarget.value)}
            placeholder={hint} />
        </label>
        {!local && <div class="mb-4">
          <label class="field mb-2"><span class="flex items-center gap-2"><KeyRound size={14} />API key</span>
            <input ref={input} type="password" disabled={remove} autoComplete="new-password" spellcheck={false}
              placeholder={checking ? 'Checking keychain…' : stored ? '••••••••   Saved in Windows Credential Manager' : 'Enter key'} />
            <p>{moved ? 'Enter a new key for the changed endpoint.' : stored ? 'Leave blank to keep your current key.' : 'Saved in Windows Credential Manager and excluded from exports.'}</p>
          </label>
          {stored && <label class="flex items-center gap-2 warning text-sm">
            <input type="checkbox" class="compare-box" checked={remove} onChange={e => setRemove(e.currentTarget.checked)} />
            Remove the saved key when I save this model
          </label>}
        </div>}
        <p>{agent?.fileProposal ? 'This manifest accepts complete text files in isolated worktrees. Inspect the diff before merging.' : action ? 'This service can perform external actions. Use trusted endpoints only. Review results on the service.'
          : local ? 'Start the local server before testing. Chat only, no file access.'
          : 'Chat only. Prompts and attached paths go to this provider and may incur charges.'}</p>
        <div class="mt-6 flex gap-2 justify-end">
          <button type="button" class="button" onClick={close}>Cancel</button>
          <button type="submit" class={'button ' + (remove ? 'discard' : 'primary')} disabled={!name.trim() || !model.trim()}>
            {saving ? 'Saving…' : remove ? 'Save and remove key' : 'Save model'}
          </button>
        </div>
      </fieldset>
    </form>
  </Modal>
}
