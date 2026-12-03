import { describe, it, expect } from 'vitest'
import { prForRef, prsByBranch, refBranchName, type PullRequest } from './pullRequests'

const pr = (number: number, headRefName: string, headRefOid?: string): PullRequest => ({
  number,
  headRefName,
  headRefOid,
  title: `pr ${number}`,
  state: 'OPEN',
  url: `https://github.com/o/r/pull/${number}`,
  isDraft: false,
})

describe('refBranchName', () => {
  it('reads a remote ref as the branch it tracks', () => {
    expect(refBranchName('origin/fix/graph-hash')).toBe('fix/graph-hash')
    expect(refBranchName('fix/graph-hash')).toBe('fix/graph-hash')
  })

  it('leaves another remote alone rather than guessing', () => {
    expect(refBranchName('windows-fork/main')).toBe('windows-fork/main')
  })
})

describe('prsByBranch', () => {
  it('finds the PR for a branch under either of its names', () => {
    const byBranch = prsByBranch([pr(412, 'fix/graph-hash')])

    expect(byBranch.get(refBranchName('fix/graph-hash'))?.number).toBe(412)
    expect(byBranch.get(refBranchName('origin/fix/graph-hash'))?.number).toBe(412)
    expect(byBranch.get('main')).toBeUndefined()
  })

  it('survives an empty list, which is what a non-GitHub repo gives', () => {
    expect(prsByBranch([]).size).toBe(0)
  })

  it('keeps the lowest-numbered PR when a branch somehow has two', () => {
    const byBranch = prsByBranch([pr(500, 'shared'), pr(412, 'shared')])

    expect(byBranch.get('shared')?.number).toBe(412)
  })
})

describe('prForRef', () => {
  const head = '899f4249341c0ffee0000000000000000000000a'
  const behind = 'a96946ad46aa'
  const byBranch = prsByBranch([pr(3023, 'ap-split/04-roadrunner', head)])
  const drawn = new Set([head.slice(0, 12), behind])

  it('links only the label on the commit the PR actually points at', () => {
    expect(
      prForRef(byBranch, 'origin/ap-split/04-roadrunner', head.slice(0, 12), drawn)?.number
    ).toBe(3023)
    expect(prForRef(byBranch, 'ap-split/04-roadrunner', behind, drawn)).toBeUndefined()
  })

  it('falls back to the remote label when the head commit is not in the graph', () => {
    const notFetched = new Set([behind, 'b0b0b0b0b0b0'])

    expect(
      prForRef(byBranch, 'origin/ap-split/04-roadrunner', 'b0b0b0b0b0b0', notFetched)?.number
    ).toBe(3023)
    expect(prForRef(byBranch, 'ap-split/04-roadrunner', behind, notFetched)).toBeUndefined()
  })

  it('links every name of the branch when gh gave no head commit', () => {
    const old = prsByBranch([pr(412, 'fix/graph-hash')])

    expect(prForRef(old, 'fix/graph-hash', 'c1', new Set(['c1']))?.number).toBe(412)
  })
})
