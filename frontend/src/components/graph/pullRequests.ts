/** Open pull requests, as `gh` reported them to the backend. */
export interface PullRequest {
  number: number
  title: string
  state: string
  url: string
  headRefName: string
  /** The commit the PR's branch points at on GitHub. Absent from older backends. */
  headRefOid?: string
  isDraft: boolean
}

/** The branch a ref names. `origin/x` and `x` are the same branch as far as a
 * PR is concerned; another remote's ref is left alone, since its branches are
 * not the ones this repo's PRs are opened from. */
export function refBranchName(name: string): string {
  return name.startsWith('origin/') ? name.slice('origin/'.length) : name
}

export function prsByBranch(prs: PullRequest[]): Map<string, PullRequest> {
  const byBranch = new Map<string, PullRequest>()
  for (const pr of prs) {
    const existing = byBranch.get(pr.headRefName)
    if (!existing || pr.number < existing.number) byBranch.set(pr.headRefName, pr)
  }
  return byBranch
}

/** The PR to show beside a branch label, if any.
 *
 * A branch's local and `origin/` labels sit on different commits whenever one is
 * ahead of the other, and linking both draws the same PR twice. Only the label on
 * the PR's head commit gets it; when that commit is not in the graph yet (not
 * fetched, or past the commit limit), the remote label stands in for it. Graph
 * hashes are abbreviated, so they are compared as prefixes of the full one. */
export function prForRef(
  byBranch: Map<string, PullRequest>,
  refName: string,
  commitHash: string,
  drawnHashes: Set<string>
): PullRequest | undefined {
  const pr = byBranch.get(refBranchName(refName))
  if (!pr?.headRefOid) return pr
  const head = pr.headRefOid
  if (head.startsWith(commitHash)) return pr
  const headDrawn = [...drawnHashes].some((hash) => head.startsWith(hash))
  return !headDrawn && refName.startsWith('origin/') ? pr : undefined
}
