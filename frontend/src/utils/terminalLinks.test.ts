/**
 * @vitest-environment jsdom
 */
import { afterEach, describe, expect, it, vi } from 'vitest'
import { openTerminalLink } from './terminalLinks'

describe('openTerminalLink', () => {
  afterEach(() => vi.restoreAllMocks())

  it('opens a web link in a new tab without asking first', () => {
    const open = vi.fn()
    vi.spyOn(window, 'open').mockImplementation(open)

    openTerminalLink('https://gravitatedxp.atlassian.net/browse/KB-58077')

    expect(open).toHaveBeenCalledWith(
      'https://gravitatedxp.atlassian.net/browse/KB-58077',
      '_blank',
      'noopener,noreferrer'
    )
  })

  it('ignores anything that is not http or https', () => {
    const open = vi.fn()
    vi.spyOn(window, 'open').mockImplementation(open)

    openTerminalLink('file:///etc/passwd')
    openTerminalLink('javascript:alert(1)')
    openTerminalLink('not a url')

    expect(open).not.toHaveBeenCalled()
  })
})
