// Store only the visible run's tail. Bound bytes as well as line count for progress bars
// and maliciously long records. Escape state persists across arbitrary IPC boundaries.
export class TerminalBuffer {
  private state: 'text' | 'esc' | 'csi' | 'str' | 'end' = 'text'
  private tail = ''
  private cr = false
  append(chunk: string) {
    let text = ''
    for (const ch of chunk) {
      if (this.state === 'str' || this.state === 'end') {
        if (ch === '\x07' || ch === '\x9c' || (this.state === 'end' && ch === '\\')) this.state = 'text'
        else this.state = ch === '\x1b' ? 'end' : 'str'
      } else if (ch === '\x1b') this.state = 'esc'
      else if (this.state === 'esc') {
        if (ch === '[') this.state = 'csi'
        else if (']P^_X'.includes(ch)) this.state = 'str'
        else if (ch >= '0') this.state = 'text'
      } else if (this.state === 'csi') {
        if (ch >= '@' && ch <= '~') this.state = 'text'
      } else if (ch === '\x9b') this.state = 'csi'
      else if (ch === '\x9d') this.state = 'str'
      else {
        if (ch === '\r' || (ch === '\n' && !this.cr)) text += '\n'
        else if (ch === '\t' || (ch >= ' ' && (ch < '\x7f' || ch > '\x9f'))) text += ch
        this.cr = ch === '\r'
      }
    }
    const lines = (this.tail + text).slice(-262144).split('\n').slice(-2000)
    this.tail = lines.join('\n')
    return lines
  }
}
