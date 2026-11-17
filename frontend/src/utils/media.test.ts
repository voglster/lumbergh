import { describe, it, expect } from 'vitest'
import { commitMediaRefs, mediaKind } from './media'
import type { CommitDiff } from '../components/diff/types'

const commit = (hash: string) => ({
  hash,
  shortHash: hash.slice(0, 7),
  message: '',
  author: '',
  relativeDate: '',
})

describe('commitMediaRefs', () => {
  it('reads a single commit against its parent', () => {
    const data: CommitDiff = { ...commit('abc'), files: [], stats: { additions: 0, deletions: 0 } }
    expect(commitMediaRefs(data)).toEqual({ old: 'abc^', new: 'abc' })
  })

  it('reads a comparison between its two ends', () => {
    const data: CommitDiff = {
      ...commit('def'),
      files: [],
      stats: { additions: 0, deletions: 0 },
      range: { from: commit('abc'), to: commit('def'), commitCount: 3 },
    }
    expect(commitMediaRefs(data)).toEqual({ old: 'abc', new: 'def' })
  })
})

describe('mediaKind', () => {
  it('knows sound, video and images regardless of case', () => {
    expect(mediaKind('voices/Hello.OGG')).toBe('audio')
    expect(mediaKind('clip.webm')).toBe('video')
    expect(mediaKind('hero.webp')).toBe('image')
    expect(mediaKind('notes.md')).toBeNull()
  })
})
