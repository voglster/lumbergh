/**
 * @vitest-environment jsdom
 */
import { cleanup, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import RemoteStatusView from './RemoteStatusView'

const handlers = {
  isPushing: false,
  isPulling: false,
  onPush: vi.fn(),
  onPull: vi.fn(),
  onPullAndPush: vi.fn(),
}

describe('RemoteStatusView', () => {
  afterEach(cleanup)

  it('says the folder is not a git repo instead of claiming it is in sync', () => {
    render(
      <RemoteStatusView
        remoteStatus={{ ahead: 0, behind: 0, error: 'Not a git repository' }}
        {...handlers}
      />
    )

    expect(screen.getByText('Not a git repository')).toBeTruthy()
    expect(screen.queryByText('All caught up')).toBeNull()
  })

  it('still reports a repo in sync with its remote', () => {
    render(
      <RemoteStatusView remoteStatus={{ ahead: 0, behind: 0, remote: 'origin' }} {...handlers} />
    )

    expect(screen.getByText('All caught up')).toBeTruthy()
  })
})
