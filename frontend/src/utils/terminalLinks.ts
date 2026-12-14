/** Open a link the terminal was handed (an OSC 8 hyperlink: text with a URL
 * behind it) in a new tab. Only web links: a program in the pane chooses the
 * URL, so `file:`, `javascript:` and the rest are ignored. */
export function openTerminalLink(uri: string): void {
  let url: URL
  try {
    url = new URL(uri)
  } catch {
    return
  }
  if (url.protocol !== 'http:' && url.protocol !== 'https:') return
  window.open(uri, '_blank', 'noopener,noreferrer')
}
