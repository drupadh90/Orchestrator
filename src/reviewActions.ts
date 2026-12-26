import type { Report, ReviewData } from './client'

export type Action = 'merge' | 'keep' | 'discard' | 'push'

export function reviewActions(data: ReviewData, comparison: boolean): Action[] {
  if (!data.token) return []
  const choices: Action[] = []
  if (comparison && data.canKeep) choices.push('keep')
  if (!comparison && data.canMerge) choices.push('merge')
  if (data.canPush) choices.push('push')
  if (data.canDiscard) choices.push('discard')
  return choices
}

export function comparable(selected: Report[], report: Report) {
  return !report.test && selected.every(other =>
    !other.test && other.taskId === report.taskId && other.project === report.project)
}

export function diffClass(line: string) {
  if (/^(diff --git |@@|--- |\+\+\+ |index )/.test(line)) return 'marker'
  if (line.startsWith('+')) return 'addition'
  if (line.startsWith('-')) return 'deletion'
  return ''
}
