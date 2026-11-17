import { useState, useEffect, useCallback, useRef, useMemo, memo } from 'react'
import { DiffView, DiffModeEnum } from '@git-diff-view/react'
import { highlighter } from '@git-diff-view/lowlight'
import { _cacheMap } from '@git-diff-view/core'
import { ArrowLeft, Play, Maximize2, Eye, Code2 } from 'lucide-react'
import { getApiBase } from '../../config'
import { diffMediaUrl, mediaKind, WORKING_TREE_REFS, type MediaRefs } from '../../utils/media'
import MediaPreview from '../MediaPreview'
import type { DiffFile } from './types'
import { extractDiffContent, getFileStats, getLangFromPath, reviewFilePrompt } from './utils'
import FilePicker from './FilePicker'
import MarkdownViewer, { MarkdownBody } from '../MarkdownViewer'
import { useTheme } from '../../hooks/useTheme'

// Disable the global File cache in @git-diff-view/core.
// The cache causes a bug where syntax highlighting is lost on re-mount:
// cached File objects carry stale highlighter metadata that tricks DiffView
// into skipping initSyntax() on subsequent renders.
_cacheMap.setMaxLength(0)

interface Props {
  file: DiffFile
  files?: DiffFile[]
  onSelectFile?: (path: string) => void
  onBack: () => void
  sessionName?: string
  /** Revisions the diff's two sides come from; omitted means working changes. */
  mediaRefs?: MediaRefs
  onFocusTerminal?: () => void
  onCloseExpanded?: () => void
  onExpand?: () => void
}

const FONT_SIZE_KEY = 'diff-font-size'
const INLINE_MARKDOWN_KEY = 'diff-inline-markdown'
const DEFAULT_FONT_SIZE = 14
const MIN_FONT_SIZE = 8
const MAX_FONT_SIZE = 20
const FONT_SIZE_STEP = 2

/** The path in the header: a picker when there are siblings to jump to, plain
 * text when this diff holds a single file. */
function Breadcrumb({
  path,
  files,
  onSelectFile,
}: {
  path: string
  files?: DiffFile[]
  onSelectFile?: (path: string) => void
}) {
  if (files && files.length > 1 && onSelectFile) {
    return <FilePicker files={files} current={path} onSelect={onSelectFile} />
  }
  return <span className="font-mono text-sm text-action truncate flex-1">{path}</span>
}

/** The markdown-only header controls: render the file inline, or blow it up
 * full screen. */
function MarkdownControls({
  content,
  filePath,
  rendered,
  onToggleRendered,
}: {
  content: string
  filePath: string
  rendered: boolean
  onToggleRendered: () => void
}) {
  const [showPreview, setShowPreview] = useState(false)
  return (
    <>
      <button
        onClick={onToggleRendered}
        data-testid="inline-markdown-toggle"
        className="px-1.5 py-0.5 text-text-muted hover:text-text-primary transition-colors"
        title={rendered ? 'Show diff' : 'Render markdown inline'}
      >
        {rendered ? <Code2 size={14} /> : <Eye size={14} />}
      </button>
      <button
        onClick={() => setShowPreview(true)}
        className="text-xs px-2 py-1 bg-action hover:brightness-110 text-white rounded"
        title="Preview new version"
      >
        Preview
      </button>
      {showPreview && (
        <MarkdownViewer
          content={content}
          filePath={filePath}
          onClose={() => setShowPreview(false)}
        />
      )}
    </>
  )
}

const FileDiff = memo(function FileDiff({
  file,
  files,
  onSelectFile,
  onBack,
  sessionName,
  mediaRefs,
  onFocusTerminal,
  onCloseExpanded,
  onExpand,
}: Props) {
  const { theme } = useTheme()
  const [renderMarkdown, setRenderMarkdown] = useState(
    () => localStorage.getItem(INLINE_MARKDOWN_KEY) === 'true'
  )
  const [hasSelection, setHasSelection] = useState(false)
  const [buttonPos, setButtonPos] = useState({ top: 0 })
  const [fontSize, setFontSize] = useState(() => {
    const stored = localStorage.getItem(FONT_SIZE_KEY)
    return stored ? Number(stored) : DEFAULT_FONT_SIZE
  })
  const selectedTextRef = useRef('')
  const contentRef = useRef<HTMLDivElement>(null)

  const changeFontSize = useCallback((delta: number) => {
    setFontSize((prev) => {
      const next = Math.min(MAX_FONT_SIZE, Math.max(MIN_FONT_SIZE, prev + delta))
      localStorage.setItem(FONT_SIZE_KEY, String(next))
      return next
    })
  }, [])

  // Memoize computed values to prevent recalculation on every render
  const hunks = useMemo(() => extractDiffContent(file.diff), [file.diff])
  const lang = useMemo(() => getLangFromPath(file.path), [file.path])
  const stats = useMemo(() => getFileStats(file.diff), [file.diff])
  // Use content from backend (full file content for proper syntax highlighting)
  const oldContent = file.oldContent ?? ''
  const newContent = file.newContent ?? ''
  const isMarkdown = file.path.endsWith('.md')
  const media = mediaKind(file.path)
  // A deleted file has no new content left to render.
  const markdownSource = newContent || oldContent
  const showInlineMarkdown = isMarkdown && renderMarkdown

  const toggleRenderMarkdown = useCallback(() => {
    setRenderMarkdown((prev) => {
      localStorage.setItem(INLINE_MARKDOWN_KEY, String(!prev))
      return !prev
    })
  }, [])

  // Memoize the data prop to prevent re-renders of DiffView
  const diffViewData = useMemo(
    () => ({
      oldFile: { fileName: file.path, fileLang: lang, content: oldContent },
      newFile: { fileName: file.path, fileLang: lang, content: newContent },
      hunks: hunks,
    }),
    [file.path, lang, oldContent, newContent, hunks]
  )

  // Track text selection in the diff area
  const handleSelectionChange = useCallback(() => {
    const selection = window.getSelection()
    if (
      selection &&
      selection.rangeCount > 0 &&
      contentRef.current?.contains(selection.anchorNode)
    ) {
      const text = selection.toString()
      selectedTextRef.current = text
      if (text.length > 0) {
        const range = selection.getRangeAt(0)
        const rangeRect = range.getBoundingClientRect()
        const containerRect = contentRef.current.getBoundingClientRect()
        const top = rangeRect.top - containerRect.top + contentRef.current.scrollTop - 32
        setButtonPos({ top: Math.max(0, top) })
      }
      setHasSelection(text.length > 0)
    } else {
      setHasSelection(false)
    }
  }, [])

  useEffect(() => {
    document.addEventListener('selectionchange', handleSelectionChange)
    return () => document.removeEventListener('selectionchange', handleSelectionChange)
  }, [handleSelectionChange])

  const sendToTerminal = async (message: string) => {
    if (!sessionName) return
    try {
      const response = await fetch(`${getApiBase()}/session/${sessionName}/send`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ text: message, send_enter: false }),
      })
      if (!response.ok) {
        console.error('Failed to send to terminal:', await response.text())
      }
      onFocusTerminal?.()
      onCloseExpanded?.()
    } catch (err) {
      console.error('Failed to send to terminal:', err)
    }
  }

  const handleSendToTerminal = async () => {
    const text = selectedTextRef.current
    if (!text || !sessionName) return

    let message = text
    let offset = newContent.indexOf(text)
    let source = newContent
    if (offset === -1) {
      offset = oldContent.indexOf(text)
      source = oldContent
    }
    if (offset !== -1) {
      const startLine = source.substring(0, offset).split('\n').length
      const endLine = startLine + text.split('\n').length - 1
      message = `From ${file.path}:${startLine}-${endLine}:\n${text}`
    } else {
      message = `From ${file.path}:\n${text}`
    }

    await sendToTerminal(message)
  }

  return (
    <div className="h-full flex flex-col">
      {/* Breadcrumb header */}
      <div className="flex items-center gap-2 p-2 bg-bg-surface border-b border-border-default">
        <button
          onClick={onBack}
          className="flex items-center gap-1 px-2 py-1 bg-control-bg hover:bg-control-bg-hover rounded text-sm"
        >
          <ArrowLeft size={14} /> Back
        </button>
        <span className="text-text-muted">/</span>
        <Breadcrumb path={file.path} files={files} onSelectFile={onSelectFile} />
        {isMarkdown && (
          <MarkdownControls
            content={markdownSource}
            filePath={file.path}
            rendered={renderMarkdown}
            onToggleRendered={toggleRenderMarkdown}
          />
        )}
        {sessionName && (
          <button
            onClick={() => sendToTerminal(reviewFilePrompt(file.path))}
            className="px-1.5 py-0.5 text-text-muted hover:text-warning transition-colors"
            title={`Ask the terminal to review ${file.path}`}
          >
            <Play size={14} />
          </button>
        )}
        <span className="text-success text-xs">+{stats.additions}</span>
        <span className="text-danger text-xs">-{stats.deletions}</span>
        <div className="flex items-center gap-0.5 ml-1">
          <button
            onClick={() => changeFontSize(-FONT_SIZE_STEP)}
            disabled={fontSize <= MIN_FONT_SIZE}
            className="px-1.5 py-0.5 text-xs bg-control-bg hover:bg-control-bg-hover disabled:opacity-30 disabled:cursor-not-allowed rounded-l"
            title="Decrease font size"
          >
            A-
          </button>
          <button
            onClick={() => changeFontSize(FONT_SIZE_STEP)}
            disabled={fontSize >= MAX_FONT_SIZE}
            className="px-1.5 py-0.5 text-xs bg-control-bg hover:bg-control-bg-hover disabled:opacity-30 disabled:cursor-not-allowed rounded-r"
            title="Increase font size"
          >
            A+
          </button>
        </div>
        {onExpand && (
          <button
            onClick={onExpand}
            className="px-1.5 py-0.5 text-xs bg-control-bg hover:bg-control-bg-hover rounded"
            title="Expand diff viewer"
          >
            <Maximize2 size={14} />
          </button>
        )}
      </div>

      {/* Diff viewer */}
      {showInlineMarkdown ? (
        <div className="flex-1 overflow-auto p-4">
          <div className="max-w-4xl mx-auto">
            <MarkdownBody content={markdownSource} />
          </div>
        </div>
      ) : media && sessionName ? (
        <MediaPreview
          kind={media}
          src={diffMediaUrl(sessionName, file.path, file.diff, mediaRefs ?? WORKING_TREE_REFS)}
          label={file.path}
        />
      ) : (
        <div
          className="flex-1 overflow-auto relative diff-font-size-override"
          ref={contentRef}
          style={{ color: 'unset', '--diff-font-size': `${fontSize}px` } as React.CSSProperties}
        >
          {hasSelection && sessionName && (
            <button
              onMouseDown={(e) => {
                e.preventDefault()
                handleSendToTerminal()
              }}
              className="z-10 text-lg bg-action hover:brightness-110 text-white rounded px-1.5 py-0.5"
              style={{ position: 'absolute', top: buttonPos.top, right: 16 }}
              title="Send selected text to terminal (no Enter)"
            >
              <Play size={18} />
            </button>
          )}
          {hunks.length > 0 ? (
            <DiffView
              data={diffViewData}
              diffViewMode={DiffModeEnum.Unified}
              diffViewTheme={theme}
              diffViewHighlight
              diffViewWrap
              registerHighlighter={highlighter}
            />
          ) : (
            <div className="flex items-center justify-center h-full text-text-muted">
              No diff content for this file
            </div>
          )}
        </div>
      )}
    </div>
  )
})

export default FileDiff
