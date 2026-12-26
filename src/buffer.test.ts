import { expect, it } from 'vitest'
import { TerminalBuffer } from './buffer'
import { elapsed } from './client'

it('strips color and window title sequences split across arbitrary events', () => {
  const tail = new TerminalBuffer()
  tail.append('A\r')
  tail.append('\n\x1b[32')
  tail.append('mB\x1b[0m\x1b]0;title')
  expect(tail.append('\x07C')).toEqual(['A', 'BC'])
})

it('bounds the history even when a CLI writes no newline', () => {
  const tail = new TerminalBuffer()
  expect(tail.append('a'.repeat(500000))[0].length).toBe(262144)
  const lines = tail.append('\nb'.repeat(2050))
  expect(lines.length).toBe(2000)
  expect(lines[0]).toBe('b')
})

it('formats run duration without wrapping after an hour', () => {
  expect(elapsed(-1)).toBe('00:00')
  expect(elapsed(3602.9)).toBe('01:00:02')
})
