import { expect, it, vi } from 'vitest'
import { matchingCommands, moveCursor } from './shortcuts'

it('searches by category and title with no side effects', () => {
  const perform = vi.fn()
  const commands = [{ title: 'Add project', section: 'Action', perform }, { title: 'Projects', section: 'Page', perform }]
  expect(matchingCommands(commands, 'PROJECT act')).toEqual([commands[0]])
  expect(matchingCommands(commands, '   ')).toEqual(commands)
  expect(matchingCommands(commands, 'unknown')).toEqual([])
  expect(perform).not.toHaveBeenCalled()
})

it('cycles through commands with arrows and handles an empty list', () => {
  expect(moveCursor(0, 5, -1)).toBe(4)
  expect(moveCursor(4, 5, 1)).toBe(0)
  expect(moveCursor(-1, 0, 1)).toBe(0)
})
