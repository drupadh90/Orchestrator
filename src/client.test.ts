import { describe, expect, it, vi } from 'vitest'
import { invoke } from '@tauri-apps/api/core'
import { address, agentStatus, call, combinePaths, message, preferenceChanges, type Settings } from './client'

vi.mock('@tauri-apps/api/core', () => ({ invoke: vi.fn() }))

it('changes only the leading agent when quick picking', () => {
  expect(address('@one-agent check @two', 'all')).toEqual('@all check @two')
  expect(address('check @two', 'one')).toEqual('@one check @two')
  expect(address('', 'one')).toEqual('@one ')
})

it('coalesces references by Windows path while preserving the spelling and order', () => {
  expect(combinePaths(['C:/Demo/a.png'], ['C:\\demo\\A.png', 'C:/Demo/b']))
    .toEqual(['C:/Demo/a.png', 'C:/Demo/b'])
})

describe('desktop transport', () => {
  it('uses a single RPC envelope with explicit parameters', async () => {
    const result = { agents: [], projects: [] }
    vi.mocked(invoke).mockResolvedValueOnce(result)
    await expect(call('bootstrap', { rescan: true })).resolves.toBe(result)
    expect(invoke).toHaveBeenLastCalledWith('rpc', { requestId: expect.any(String), method: 'bootstrap', params: { rescan: true } })
  })
  it('uses the original ticket to rejoin a timed-out request', async () => {
    const before = vi.mocked(invoke).mock.calls.length
    vi.mocked(invoke).mockRejectedValueOnce('No reply to chat within 210s').mockResolvedValueOnce('ok')
    await expect(call('chat',{prompt:'hello'})).resolves.toBe('ok')
    const calls = vi.mocked(invoke).mock.calls.slice(before)
    expect(calls).toHaveLength(2)
    expect(calls[0]).toEqual(calls[1])
  })
  it('propagates the exact desktop error for display', async () => {
    const reason = 'Agent failed (code 2)\nunknown option'
    vi.mocked(invoke).mockRejectedValueOnce(reason)
    await expect(call('bootstrap')).rejects.toBe(reason)
    expect(invoke).toHaveBeenLastCalledWith('rpc', { requestId: expect.any(String), method: 'bootstrap', params: {} })
    expect(message(reason)).toBe(reason)
    expect(message(new Error(reason))).toBe(reason)
    expect(message({ message: reason })).toBe(reason)
  })
})

describe('CLI discovery', () => {
  it('does not equate a path with authentication', () => {
    expect(agentStatus({ path: 'cli.exe', error: null, status: 'detected' }).label).toBe('Detected')
  })
  it('surfaces probe failures even when the binary exists', () => {
    expect(agentStatus({ path: 'cli.exe', error: 'timeout', status: 'error' }).tone).toBe('warning')
  })
  it('requires a path to display detection', () => {
    expect(agentStatus({ path: null, error: null, status: 'detected' }).label).toBe('Not installed')
  })
  it('displays API agents independently of executable discovery', () => {
    const api = { type: 'api', path: null, error: null, status: 'configured' } as const
    expect(agentStatus(api).label).toBe('Untested')
    expect(agentStatus({ ...api, connected: true }).label).toBe('Connected')
  })
})

describe('settings changes', () => {
  const initial: Settings = { theme: 'dark', concurrency: 1, perAgent: 1, dataDir: '/data', conductor: '' }
  it('allows a draft to be reverted without a redundant save', () => {
    expect(preferenceChanges(initial, { ...initial })).toEqual({})
  })
  it('sends just the selected conductor id and disables it by clearing the id', () => {
    const enabled = { ...initial, conductor: 'reviewer' }
    expect(preferenceChanges(initial, enabled)).toEqual({ conductor: 'reviewer' })
    expect(preferenceChanges(enabled, initial)).toEqual({ conductor: '' })
  })
  it('clears the provider when switching to an on-device brain', () => {
    const hosted = { ...initial, brainTier: 'provider', conductor: 'reviewer', brainSetup: true } as const
    const local = { ...hosted, brainTier: 'low', conductor: '', brainIdle: 90 } as const
    expect(preferenceChanges(hosted, local)).toEqual({ brainTier: 'low', conductor: '', brainIdle: 90 })
  })
  it('preserves a zero paid budget and keeps queue and goal limits separate', () => {
    const draft = { ...initial, maxPaidRuns: 0, maxIterations: 2, maxGoalMinutes: 5 }
    expect(preferenceChanges(initial, draft)).toEqual({ maxPaidRuns: 0, maxIterations: 2, maxGoalMinutes: 5 })
  })
  it('only sends edited values and excludes the database path', () => {
    expect(preferenceChanges(initial, { ...initial, dataDir: '/elsewhere', concurrency: 3, theme: 'light' }))
      .toEqual({ concurrency: 3, theme: 'light' })
    expect(preferenceChanges(initial, { ...initial, perAgent: 2 })).toEqual({ perAgent: 2 })
  })
})
