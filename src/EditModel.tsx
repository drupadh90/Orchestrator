import { invoke } from '@tauri-apps/api/core'
import { confirm } from '@tauri-apps/plugin-dialog'
import { useEffect, useRef, useState } from 'preact/hooks'
import { KeyRound } from 'lucide-preact'
import { type Agent, type Provider, call, message, providers } from './client'
import { Modal, Notice } from './ui'

export type Preset = { provider: Provider, name: string }
type Preview = { models?: string[], message?: string, token?: string }
type Operation = '' | 'model-test' | 'model-list' | 'save'

export function EditModel({ agent, close, saved, preset }: {
  agent: Agent | null, close: () => void, saved: () => void, preset?: Preset
}) {
  const [id, setId] = useState(agent?.id)
  const [name, setName] = useState(agent?.name ?? preset?.name ?? '')
  const [provider, setProvider] = useState<Provider>(agent?.provider ?? preset?.provider ?? 'openai')
  const local = provider === 'ollama' || provider.endsWith('-local')
  const cloud = provider === 'jules' || provider === 'copilot-cloud'
  const compatible = provider.startsWith('compatible')
  const mcp = provider.startsWith('mcp-')
  const grok = provider === 'grok-bot'
  const dots = provider === 'chatgpt-dots'
  const endpoint = compatible || provider.startsWith('webhook') || mcp || provider === 'suparagent' || dots || grok
  const named = !endpoint || compatible || mcp
  const [address, setAddress] = useState(endpoint ? agent?.model?.split('|')[0].trim() ?? '' : '')
  const [model, setModel] = useState(endpoint ? agent?.model?.split('|')[1]?.trim() ?? '' : agent?.model ?? '')
  const [stored, setStored] = useState(false)
  const [checking, setChecking] = useState(!!agent && !local)
  const [busy, setBusy] = useState<Operation>('')
  const [error, setError] = useState('')
  const [remove, setRemove] = useState(false)
  const [preview, setPreview] = useState<Preview>()
  const [options, setOptions] = useState<string[]>([])
  const input = useRef<HTMLInputElement>(null)
  const moved = endpoint && !!agent && address.trim() !== agent.model?.split('|')[0].trim()
  const external = cloud || (endpoint && !compatible)
  const fixed = !!(agent && 'manifest' in agent && agent.manifest)
  const packed = endpoint ? address.trim() + (named ? ' | ' + model.trim() : '') : model.trim()
  const pending = checking ? 'Checking Credential Manager…' : busy ? 'Wait for the connection request to finish' : undefined
  const reason = pending || (
    endpoint && !address.trim() ? 'Enter an endpoint' : named && !model.trim() ? 'Enter a model or target' : '')
  const saveReason = reason || (!name.trim() ? 'Enter a name for this connection' : '')
  const hint = dots ? 'HTTPS bridge URL ending in /ask' : grok ? 'Routine webhook URL' : compatible ?
    local ? 'http://127.0.0.1:1234/v1' : 'https://api.example.com/v1' : 'Endpoint URL'
  const privacy = grok ? 'Choose a webhook trigger in your Grok Bot routine. Paste the HTTPS URL and enter its separate bearer key. A real test event may run the routine. Check Bot chat for the outcome.' :
    dots ? 'Connect your MCP Events plugin to an eligible dot. Subscribe to question.created and enable the reply tool. Use your bridge’s /ask endpoint and bearer key. The test checks subscription access.' :
    agent?.fileProposal ? 'This manifest accepts complete file proposals in isolated worktrees. Inspect the diff before merging.' :
    cloud ? 'Supply a repository the provider can access. This test checks access. Submitted work must be reviewed at the provider.' :
    external ? 'Tests may perform real external actions. Use a trusted service and review the result there.' :
    local ? 'Start your local server first. This profile sends text only. Check whether your chosen model uses a cloud service.' :
    'Prompts and attached paths go to this provider. A test sends a short request and may incur a charge.'

  useEffect(() => {
    if (!agent || local) return
    void invoke<boolean>('has_key', { id: agent.credentialId ?? agent.id, provider }).then(setStored)
      .catch(e => setError(message(e))).finally(() => setChecking(false))
  }, [])

  function reset(clearList = false) {
    setError('')
    setPreview(undefined)
    if (clearList) setOptions([])
  }
  function secretFor(check: boolean) {
    if (local || remove) return ''
    const key = input.current?.value ?? ''
    if (key && !/^[!-~]{1,1280}$/.test(key)) throw Error('Use 1–1,280 printable ASCII characters without spaces.')
    if (check && stored && !key) throw Error('Re-enter the key for an unsaved check. You can use Connect / Test on the saved profile with the stored key.')
    if (!key && (!stored || moved)) throw Error('Enter an API key for this destination.')
    return key
  }
  async function inspect(action: 'model-list' | 'model-test') {
    if (busy || checking || remove) return
    setBusy(action)
    setError('')
    try {
      const key = secretFor(true)
      const test = action === 'model-test'
      if (test && !local && !await confirm(privacy + '\n\nSend a test to ' + providers[provider] +
        (endpoint ? ' at ' + address : '') + '?', { title: 'Test connection', kind: 'warning' })) return
      if (test) setPreview(undefined)
      const result = await call<Preview>('agent.plan', {
        action, provider, model: test ? packed : address.trim(), key, confirmed: test
      })
      if (test) setPreview(result)
      else setOptions(result.models || [])
    } catch (e) {
      setError(message(e))
    } finally {
      setBusy('')
    }
  }

  async function save(event: Event) {
    event.preventDefault()
    if (saveReason) return
    setBusy('save')
    setError('')
    try {
      if (!local && moved && remove) throw Error('Restore the original endpoint to remove its key.')
      const key = secretFor(false)
      const record = await call<Agent>('agent.save', { id, type: 'api', name: name.trim(), provider, model: packed })
      setId(record.id)
      saved()
      if (!local && (remove || key)) {
        const target = { id: record.credentialId ?? record.id, provider }
        try {
          if (remove) await invoke('remove_key', target)
          else await invoke('store_key', { ...target, key })
        } catch (e) {
          setError('Profile saved. Windows could not update the key. ' + message(e))
          return
        }
      }
      if (preview?.token && !remove && !agent?.fileProposal) {
        const token = preview.token
        setPreview(undefined)
        await call('agent.plan', { action: 'confirm-preview', id: record.id, token, key })
      }
      if (input.current) input.current.value = ''
      close()
    } catch (e) {
      setError(message(e))
    } finally {
      setBusy('')
    }
  }

  return <Modal title={agent ? 'Edit connection' : preset ? 'Connect ' + preset.name : 'Add API model'}
    close={close} closeBlocked={busy ? pending : undefined}>
    <form class="dialog-form" onSubmit={save} autoComplete="off">
      <fieldset disabled={!!busy || checking} title={pending}>
        <label class="field">Provider
          <select value={provider} disabled={!!id || !!preset} title={pending || (id || preset ? 'Add another profile to change provider' : undefined)} onChange={e => {
            setProvider(e.currentTarget.value as Provider)
            if (input.current) input.current.value = ''
            reset(true)
            setModel('')
            setAddress('')
          }}>
            {Object.entries(providers).map(([key, label]) => <option value={key} key={key}>{label}</option>)}
          </select>
        </label>
        <label class="field">Agent name
          <input required value={name} maxLength={80} readOnly={fixed} placeholder="Code reviewer" onInput={e => setName(e.currentTarget.value)} />
          {id && <p>Address this agent as <code>@{id}</code>.</p>}
        </label>
        {endpoint && <label class="field">Endpoint URL
          <input required type="url" value={address} spellcheck={false} readOnly={fixed} placeholder={hint}
            onInput={e => { setAddress(e.currentTarget.value); reset(true) }} />
        </label>}
        {named && <label class="field">{cloud ? 'Repository and branch' : mcp ? 'Tool name' : 'Model ID'}
          <input required value={model} spellcheck={false} readOnly={fixed} list="provider-models"
            onInput={e => { setModel(e.currentTarget.value); reset() }}
            placeholder={cloud ? 'owner/repository@branch' : mcp ? 'Exact MCP tool name' : 'Choose or enter an exact model ID'} />
          <datalist id="provider-models">{options.map(v => <option key={v} value={v} />)}</datalist>
        </label>}
        {!local && <div class="mb-4">
          <label class="field mb-2"><span class="flex items-center gap-2"><KeyRound size={14} />API key</span>
            <input ref={input} type="password" disabled={remove} autoComplete="new-password" spellcheck={false}
              onInput={() => reset(true)} title={pending || (remove ? 'Uncheck Remove to enter a key' : undefined)}
              placeholder={checking ? 'Checking keychain…' : stored ? 'Saved in Windows Credential Manager' : 'Enter key'} />
            <p>{moved ? 'Enter a new key for the changed endpoint.' : stored ? 'Leave blank to keep the key. Re-enter it for an unsaved check.' : 'Saved in Windows Credential Manager and excluded from exports.'}
              {' '}Use 1–1,280 printable ASCII characters without spaces. Windows limits UTF-16 credentials to 2,560 bytes.</p>
          </label>
          {stored && <label class="flex items-center gap-2 warning text-sm">
            <input type="checkbox" class="compare-box" checked={remove} onChange={e => { setRemove(e.currentTarget.checked); reset(true) }} />
            Remove the saved key when I save this model
          </label>}
        </div>}
        <p>{privacy}</p>
        {fixed && <p>Edit the adapter JSON and rescan to change this connection.</p>}
        {error && <Notice text={error} />}
        {preview?.message && <p class="positive mt-3" role="status">{preview.message}</p>}
        {options.length > 0 && <label class="field mt-3">Available models
          <select value={model} onChange={e => { setModel(e.currentTarget.value); reset() }}>
            <option value="">Choose from {options.length} models</option>
            {options.map(v => <option key={v} value={v}>{v}</option>)}
          </select>
        </label>}
        <div class="mt-5 flex gap-2 flex-wrap justify-end">
          {!external && !fixed && !remove && <button type="button" class="button small" disabled={compatible && !address.trim()}
            title={pending || (compatible && !address.trim() ? 'Enter the base URL first' : 'Request a catalog from this provider')}
            onClick={() => inspect('model-list')}>{busy === 'model-list' ? 'Fetching…' : 'Fetch models'}</button>}
          {!remove && <button type="button" class="button small" disabled={!!reason} title={reason || privacy}
            onClick={() => inspect('model-test')}>{busy === 'model-test' ? 'Testing…' : 'Test connection'}</button>}
          <button type="button" class="button small" onClick={close}>Cancel</button>
          <button type="submit" class={'button small ' + (remove ? 'discard' : 'primary')} title={saveReason || undefined} disabled={!!saveReason}>
            {busy === 'save' ? 'Saving…' : remove ? 'Save and remove key' : preview?.token && !agent?.fileProposal ? 'Save & connect' : 'Save profile'}
          </button>
        </div>
      </fieldset>
    </form>
  </Modal>
}
