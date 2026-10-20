// Live contract check against a running stack. Skipped unless RG_LIVE=1.
//   1. start the backend:   python -m uvicorn app.main:app --port 8000
//   2. start the dev server: npm run dev -- --port 5175 --strictPort
//   3. run:                  RG_LIVE=1 RG_BASE=http://localhost:5175 npm test
// Requests go through the Vite /api proxy, so this also covers the proxy rewrite.
// RG_LIVE_ASK=1 additionally makes one real /ask call (one Gemini request).
// RG_REPO=owner/name picks an already-indexed repo (default psf/requests).
import { beforeAll, describe, expect, it, vi } from 'vitest'
import type { ApiError } from './errors'
import {
  askQuestion,
  cloneRepo,
  getGraph,
  getHealth,
  getRepoStatus,
  getSymbolNeighbors,
  indexRepo,
  searchSymbols,
} from './endpoints'

const live = process.env.RG_LIVE === '1'
const base = process.env.RG_BASE ?? 'http://localhost:5175'
const [owner, repo] = (process.env.RG_REPO ?? 'psf/requests').split('/')

const failure = async (p: Promise<unknown>) => {
  try {
    await p
  } catch (e) {
    return e as ApiError
  }
  throw new Error('expected the promise to reject')
}

describe.skipIf(!live)('live API contract', () => {
  beforeAll(() => {
    const realFetch = globalThis.fetch
    vi.stubGlobal('fetch', (input: string, init?: RequestInit) =>
      realFetch(input.startsWith('/') ? base + input : input, init),
    )
  })

  it('health', async () => {
    expect(await getHealth()).toEqual({ message: 'Hello World', status: 'running', app: 'RepoGraph' })
  })

  it('graph: valid, no dangling edges, unique ids', async () => {
    const g = await getGraph(owner, repo)
    expect(g.nodes.length).toBeGreaterThan(0)
    const ids = new Set(g.nodes.map((n) => n.id))
    expect(ids.size).toBe(g.nodes.length)
    expect(g.edges.every((e) => ids.has(e.source) && ids.has(e.target))).toBe(true)
  })

  it('status counts match the graph payload', async () => {
    const [g, s] = await Promise.all([getGraph(owner, repo), getRepoStatus(owner, repo)])
    expect(s.nodes).toBe(g.nodes.length)
    expect(s.edges).toBe(g.edges.length)
  })

  it('status of an unknown repo is a backend error, graph is not_found', async () => {
    expect((await failure(getRepoStatus('nobody', 'nothing'))).kind).toBe('backend')
    expect((await failure(getGraph('nobody', 'nothing'))).kind).toBe('not_found')
  })

  it('symbol neighbours', async () => {
    const r = await getSymbolNeighbors(owner, repo, 'Session.request')
    expect(r.callees.length).toBeGreaterThan(0)
    expect((await failure(getSymbolNeighbors(owner, repo, 'zzz_nope'))).kind).toBe('not_found')
  })

  it('search returns normalised hits; unknown repo is empty', async () => {
    const hits = await searchSymbols(owner, repo, 'session retries')
    expect(hits.length).toBeGreaterThan(0)
    expect(hits[0].file).not.toMatch(/\\|^[A-Za-z]:/)
    expect(await searchSymbols('nobody', 'nothing', 'x')).toEqual([])
  })

  it('index of a repo that was never cloned is not_found', async () => {
    expect((await failure(indexRepo('nobody', 'nothing'))).kind).toBe('not_found')
  })

  // Clone success/failure is deliberately not exercised here: a failed clone leaves an empty
  // data/repositories/<owner>/<repo> folder and git may prompt for credentials. Covered in Phase 2.
  it('clone: a malformed URL is rejected client-side', async () => {
    expect((await failure(cloneRepo('nonsense'))).kind).toBe('validation')
  })

  it('ask on an unindexed repo is the answer-only "No context found" shape', async () => {
    const r = await askQuestion('nobody', 'nothing', 'hello')
    expect(r.noContext).toBe(true)
  })

  it.skipIf(process.env.RG_LIVE_ASK !== '1')(
    'ask on an indexed repo returns answer, path and sources',
    async () => {
      const r = await askQuestion(owner, repo, 'Who calls Session.send?')
      expect(r.noContext).toBe(false)
      expect(r.answer.length).toBeGreaterThan(20)
      expect(r.direction).toBe('in')
      expect(r.sources.length).toBeGreaterThan(0)
      expect(r.sources.every((s) => !/\\|^[A-Za-z]:/.test(s.file) && s.startLine !== null)).toBe(true)
    },
    120_000,
  )

  it('a proxied error is not mistaken for CORS: 404 body is readable', async () => {
    const e = await failure(getGraph('nobody', 'nothing'))
    expect(e.message).toMatch(/clone it first/i)
  })
})

describe.skipIf(!live)('live: nothing listening', () => {
  it('network failure maps to ApiError(network)', async () => {
    vi.stubGlobal('fetch', () => Promise.reject(new TypeError('fetch failed')))
    expect((await failure(getHealth())).kind).toBe('network')
    vi.unstubAllGlobals()
  })
})
