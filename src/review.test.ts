import { expect, it } from 'vitest'
import { comparable, diffClass, reviewActions } from './reviewActions'
import type { Report } from './client'

const actions = { token: 'ticket', diff: 'changes', canMerge: true, canDiscard: true, canKeep: true, canPush: false }

it('blocks git approval controls without a review token', () => {
  expect(reviewActions({ ...actions, token: '' }, false)).toEqual([])
  expect(reviewActions(actions, false)).toEqual(['merge', 'discard'])
  expect(reviewActions(actions, true)).toEqual(['keep', 'discard'])
  expect(reviewActions({ ...actions, canKeep: false }, true)).toEqual(['discard'])
})
it('restricts comparisons to a single coding task and project', () => {
  const first = { id: 'a', project: 'repo', taskId: 'task', test: false } as Report
  const second = { ...first, id: 'b' }
  expect(comparable([first], second)).toBe(true)
  expect(comparable([first], { ...second, taskId: 'other' })).toBe(false)
  expect(comparable([first], { ...second, project: 'other' })).toBe(false)
  expect(comparable([], { ...second, test: true })).toBe(false)
})
it('distinguishes file markers from inserted and removed lines', () => {
  expect(diffClass('+++ b/source.ts')).toBe('marker')
  expect(diffClass('+new')).toBe('addition')
  expect(diffClass('-old')).toBe('deletion')
  expect(diffClass(' context')).toBe('')
})
