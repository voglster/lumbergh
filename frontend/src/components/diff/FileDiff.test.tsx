/**
 * @vitest-environment jsdom
 */
import { describe, it, expect, vi, afterEach, beforeEach } from 'vitest'
import { render, screen, fireEvent, cleanup } from '@testing-library/react'
import FileDiff from './FileDiff'
import { ThemeProvider } from '../../hooks/useTheme'
import type { DiffFile } from './types'

vi.mock('@git-diff-view/react', () => ({
  DiffView: () => <div data-testid="diff-view" />,
  DiffModeEnum: { Unified: 1 },
}))
vi.mock('@git-diff-view/lowlight', () => ({ highlighter: {} }))
vi.mock('@git-diff-view/core', () => ({ _cacheMap: { setMaxLength: () => {} } }))
vi.mock('../MarkdownViewer', () => ({
  default: () => <div data-testid="markdown-modal" />,
  MarkdownBody: ({ content }: { content: string }) => (
    <div data-testid="markdown-body">{content}</div>
  ),
}))

const markdownFile: DiffFile = {
  path: 'docs/notes.md',
  diff: '--- a\n+++ b\n@@ -1 +1 @@\n-old\n+# New\n',
  oldContent: 'old\n',
  newContent: '# New\n',
}

afterEach(cleanup)
beforeEach(() => localStorage.clear())

function renderFile(file: DiffFile = markdownFile) {
  return render(
    <ThemeProvider>
      <FileDiff file={file} onBack={() => {}} />
    </ThemeProvider>
  )
}

describe('inline markdown rendering', () => {
  it('swaps the diff for rendered markdown and back', () => {
    renderFile()
    expect(screen.getByTestId('diff-view')).toBeTruthy()

    fireEvent.click(screen.getByTestId('inline-markdown-toggle'))
    expect(screen.queryByTestId('diff-view')).toBeNull()
    expect(screen.getByTestId('markdown-body').textContent).toBe('# New\n')

    fireEvent.click(screen.getByTestId('inline-markdown-toggle'))
    expect(screen.getByTestId('diff-view')).toBeTruthy()
  })

  it('renders the old content when the file was deleted', () => {
    renderFile({ ...markdownFile, newContent: '' })
    fireEvent.click(screen.getByTestId('inline-markdown-toggle'))
    expect(screen.getByTestId('markdown-body').textContent).toBe('old\n')
  })

  it('remembers the choice for the next markdown file', () => {
    renderFile()
    fireEvent.click(screen.getByTestId('inline-markdown-toggle'))
    cleanup()
    renderFile()
    expect(screen.getByTestId('markdown-body')).toBeTruthy()
  })

  it('offers no toggle for non-markdown files', () => {
    renderFile({ ...markdownFile, path: 'backend/git_utils.py' })
    expect(screen.queryByTestId('inline-markdown-toggle')).toBeNull()
  })
})

describe('media previews', () => {
  const soundFile: DiffFile = {
    path: 'assets/voices/hello.ogg',
    diff: 'diff --git a/assets/voices/hello.ogg b/assets/voices/hello.ogg\nBinary files a/x and b/x differ',
  }

  function renderMedia(file: DiffFile, mediaRefs?: { old: string; new: string | null }) {
    return render(
      <ThemeProvider>
        <FileDiff file={file} onBack={() => {}} sessionName="octo" mediaRefs={mediaRefs} />
      </ThemeProvider>
    )
  }

  function mediaSrc(container: HTMLElement, selector: string) {
    return decodeURIComponent(container.querySelector(selector)?.getAttribute('src') ?? '')
  }

  it('plays a sound file from the working tree', () => {
    const { container } = renderMedia(soundFile)
    expect(mediaSrc(container, 'audio')).toContain('/sessions/octo/files/assets/voices/hello.ogg')
    expect(screen.queryByTestId('diff-view')).toBeNull()
  })

  it('loads the file as it stands at the viewed commit', () => {
    const { container } = renderMedia(soundFile, { old: 'abc123^', new: 'abc123' })
    const src = mediaSrc(container, 'audio')
    expect(src).toContain('/sessions/octo/git/blob?')
    expect(src).toContain('ref=abc123&')
    expect(src).toContain('path=assets/voices/hello.ogg')
  })

  it('shows a deleted file as it was before the deletion', () => {
    const deleted: DiffFile = {
      path: 'shots/old.png',
      diff: 'diff --git a/shots/old.png b/shots/old.png\ndeleted file mode 100644\nBinary files a/shots/old.png and /dev/null differ',
    }
    const { container } = renderMedia(deleted, { old: 'HEAD', new: null })
    expect(mediaSrc(container, 'img')).toContain('ref=HEAD&')
  })
})
