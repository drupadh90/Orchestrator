import { invoke } from '@tauri-apps/api/core'

export const providers = {
  openai: 'OpenAI', anthropic: 'Anthropic', xai: 'xAI / Grok',
  gemini: 'Gemini', openrouter: 'OpenRouter', ollama: 'Ollama',
  deepseek: 'DeepSeek', compatible: 'OpenAI compatible', 'compatible-local': 'OpenAI compatible (local)',
  webhook: 'HTTP webhook', 'webhook-local': 'HTTP webhook (local)',
  'mcp-http': 'MCP over HTTP', 'mcp-local': 'MCP over HTTP (local)',
  suparagent: 'Suparagent', 'chatgpt-dots': 'ChatGPT Dots · MCP bridge', 'grok-bot': 'Grok Bot · submit only',
  'copilot-cloud': 'Copilot cloud · submit only', jules: 'Jules · submit only'
}
export type Provider = keyof typeof providers

export type Agent = {
  id: string
  name: string
  path: string | null
  version: string | null
  url: string
  editVerified?: boolean
  managed?: boolean
  verification?: string
  limitations?: string
  capabilities?: string[]
  kind?: string
  fileProposal?: boolean
  credentialId?: string
  register?: string
  remoteAction?: boolean
  install?: string[]
  template: string
  type: 'cli' | 'custom' | 'api'
  provider?: Provider
  model?: string
  connected: boolean
  env: Record<string, string>
  status: string
  error: string | null
}

export type Run = {
  id: string
  taskId: string
  task: string
  agent: string
  project: string
  goal?: { iteration: number, phase: string, reason: string, criteria: string[], choice?: { effort:string, model:string }, history?: {checks:string[]}[] }
  submissionOnly?: boolean
  disconnectOnly?: boolean
  cwd: string
  branch: string
  started: number | null
  finished: number | null
  status: 'queued' | 'running' | 'succeeded' | 'submitted' | 'stopped' | 'failed'
  error: string
  test: boolean
}

export function active(run: Run) {
  return run.status === 'queued' || run.status === 'running'
}

export function elapsed(seconds: number) {
  const s = Math.max(0, Math.floor(seconds))
  return [Math.floor(s / 3600), Math.floor(s / 60) % 60, s % 60].slice(s >= 3600 ? 0 : 1)
    .map(n => String(n).padStart(2, '0')).join(':')
}

export type Settings = {
  project?: string
  concurrency: number
  perAgent: number
  theme: 'dark' | 'light'
  dataDir: string
  conductor: string
  brainTier?: string
  brainSetup?: boolean
  brainIdle?: number
  maxPaidRuns?: number
  maxGoalMinutes?: number
  maxIterations?: number
}

export type Download = {id?: string, phase?: string, attempt?:number, detail?:string, revision?:number, tier: string, total: number, received: number, error: string, done: boolean}
export type Brain = {
  folder?:string, free?:number, runtimePartial?:number, error?:string, logPath?:string, verifying?:boolean, vcError?:string, revision?:number
  ramMiB: number, runtimeSize: number, runtime: boolean, recommended: string, model: string
  awake: boolean, usedMiB: number, generating: boolean, download?: Download | null
  tiers: {needed?: number, present?: boolean, id: string, name: string, size: number, ram: string, context: number, installed: boolean, partial: number}[]
}

export type Project = {
  path: string
  name: string
  git: boolean
  branch: string
  dirty: boolean
  commits: string[]
  error: string
}

export type ChatMessage = {
  role: 'user' | 'assistant'
  text: string
  runs: string[]
}

export type ChatReply = {kind: 'plan', text: string, token: string, parallel: boolean} | { kind: 'remote', token: string, text: string } | {
  kind: 'propose'
  agent: string
  task: string
  text: string
} | {
  kind: 'pick' | 'confirm' | 'summary' | 'runs'
  text: string
  runs?: Run[]
  agents?: string[]
}

export function address(prompt: string, id: string) {
  return '@' + id + ' ' + prompt.replace(/^\s*@[\w-]+(?:\s+|$)/, '')
}

export function combinePaths(existing: string[], added: string[]) {
  const paths = new Map<string, string>()
  for (const path of [...existing, ...added]) {
    const key = path.toLowerCase().replaceAll('/', '\\')
    if (!paths.has(key)) paths.set(key, path)
  }
  return [...paths.values()]
}

export type Workspace = {
  today?: number
  warning?: string
  brain: Brain
  agents: Agent[]
  settings: Settings
  projects: Project[]
  messages: ChatMessage[]
  runs: Run[]
  reports: Report[]
}

export type Report = {
  id: string
  taskId: string
  task: string
  agent: string
  project: string
  status: Run['status']
  duration: number
  summary: string
  tests: string
  files: string[]
  stat: string
  disposition: 'open' | 'merged' | 'discarded' | 'archived' | 'pushed'
  finished: number
  test: boolean
}

export type ReviewData = {
  diff: string
  token: string
  canMerge: boolean
  canKeep: boolean
  canDiscard: boolean
  canPush: boolean
}

export type HistoryData = { runs: Run[], reports: Report[], more: boolean }

export type Stats = {
  app: number
  runs: Record<string, number>
}

export function call<T>(method: string, params: Record<string, unknown> = {}) {
  const requestId = crypto.randomUUID()
  const request = () => invoke<T>('rpc', { method, params, requestId })
  return request().catch(e => {
    // Rejoin a still-pending request. Never retry on a worker disconnect.
    if (message(e).startsWith('No reply to ')) return request()
    throw e
  }).finally(() => { if (typeof window !== 'undefined') window.dispatchEvent(new CustomEvent('rpc-done', {detail:requestId})) })
}

export function message(error: unknown): string {
  if (error instanceof Error) return error.message
  if (error && typeof error === 'object' && 'message' in error) return String(error.message)
  return String(error)
}

export function agentStatus(agent: Pick<Agent, 'path' | 'error' | 'status'> & Partial<Pick<Agent, 'connected' | 'type'>>) {
  if (agent.status === 'scanning') return { label: 'Scanning…', tone: '' }
  if (agent.status === 'needs login') return { label: 'Needs login', tone: 'warning' }
  if (agent.connected) return { label: 'Connected', tone: 'positive' }
  if (agent.error || agent.status === 'error') return { label: 'Check failed', tone: 'warning' }
  if (agent.type === 'api') return { label: 'Untested', tone: '' }
  if (agent.path) return { label: 'Detected', tone: '' }
  return { label: 'Not installed', tone: '' }
}

// Only editable fields cross IPC. Saving a stale draft must not roll back other changes.
export function preferenceChanges(settings: Settings, draft: Settings) {
  const fields = ['theme', 'concurrency', 'perAgent', 'conductor', 'brainTier', 'brainIdle', 'brainSetup', 'maxIterations', 'maxPaidRuns', 'maxGoalMinutes'] as const
  return Object.fromEntries(fields.filter(key => settings[key] !== draft[key]).map(key => [key, draft[key]]))
}
