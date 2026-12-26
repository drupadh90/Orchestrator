export type Command = { title: string, section: string, perform: () => void }

export function matchingCommands(commands: Command[], query: string) {
  const words = query.trim().toLowerCase().split(/\s+/)
  return commands.filter(({ title, section }) => {
    const text = (section + ' ' + title).toLowerCase()
    return words.every(word => text.includes(word))
  })
}

export function moveCursor(index: number, count: number, step: 1 | -1) {
  return count > 0 ? (index + step + count) % count : 0
}
