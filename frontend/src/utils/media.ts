import { getApiBase } from '../config'
import type { CommitDiff } from '../components/diff/types'

export type MediaKind = 'image' | 'audio' | 'video'

const EXTENSION_KINDS: Record<string, MediaKind> = {
  '.png': 'image',
  '.jpg': 'image',
  '.jpeg': 'image',
  '.gif': 'image',
  '.svg': 'image',
  '.webp': 'image',
  '.ico': 'image',
  '.bmp': 'image',
  '.avif': 'image',
  '.ogg': 'audio',
  '.oga': 'audio',
  '.opus': 'audio',
  '.mp3': 'audio',
  '.wav': 'audio',
  '.flac': 'audio',
  '.m4a': 'audio',
  '.aac': 'audio',
  '.weba': 'audio',
  '.mp4': 'video',
  '.webm': 'video',
  '.mov': 'video',
  '.m4v': 'video',
  '.ogv': 'video',
}

export function mediaKind(path: string): MediaKind | null {
  const ext = path.slice(path.lastIndexOf('.')).toLowerCase()
  return EXTENSION_KINDS[ext] ?? null
}

/** Where each side of a diff lives: a git revision, or `null` for the working tree. */
export interface MediaRefs {
  old: string
  new: string | null
}

export const WORKING_TREE_REFS: MediaRefs = { old: 'HEAD', new: null }

export function workingTreeFileUrl(path: string, sessionName?: string): string {
  const base = sessionName ? `/sessions/${sessionName}/files/${path}` : `/files/${path}`
  return `${getApiBase()}${base}?raw=1`
}

function blobUrl(sessionName: string, ref: string, path: string): string {
  const query = new URLSearchParams({ ref, path })
  return `${getApiBase()}/sessions/${sessionName}/git/blob?${query}`
}

/** A file shown in a diff, as it stands on the side that still has it: the new
 * side normally, the old side when the diff deletes it. */
export function diffMediaUrl(
  sessionName: string,
  path: string,
  diff: string,
  refs: MediaRefs
): string {
  if (/^deleted file mode /m.test(diff)) return blobUrl(sessionName, refs.old, path)
  if (refs.new === null) return workingTreeFileUrl(path, sessionName)
  return blobUrl(sessionName, refs.new, path)
}

/** The two sides of a commit's diff, or of a comparison between two commits. */
export function commitMediaRefs(data: CommitDiff): MediaRefs {
  if (data.range) return { old: data.range.from.hash, new: data.range.to.hash }
  return { old: `${data.hash}^`, new: data.hash }
}
