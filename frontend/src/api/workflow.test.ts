import { afterEach, describe, expect, it, vi } from 'vitest'
import { openRepo, type OpenPhase } from './workflow'
import debug from './__fixtures__/debug.json'
import debugMissing from './__fixtures__/debug_missing.json'

type Step = Response | Error | (() => Response | Error)

/** Routes fetch calls by "METHOD path" and plays each route's steps in order (the last one repeats). */
function routes(table: Record<string, Step[]>) {
  const calls: string[] = []
  const counters: Record<string, number> = {}
  vi.stubGlobal(
    'fetch',
    vi.fn(async (url: string, init?: RequestInit) => {
      const key = `${init?.method ?? 'GET'} ${url.split('?')[0]}`
      calls.push(key)
      const steps = table[key]
      if (!steps) throw new Error(`unexpected request: ${key}`)
      const i = (counters[key] = (counters[key] ?? -1) + 1)
      let step = steps[Math.min(i, steps.length - 1)]
      if (typeof step === 'function') step = step()
      if (step instanceof Error) throw step
      return step.clone()
    }),
  )
  return calls
}

const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status })
const cloneOk = json(200, {
  message: 'Repo cloned successfully',
  full_path: '/data/repositories/o/r',
  owner: 'o',
  repo_name: 'r',
  graph: { nodes: 7, edges: 9 },
})
const STATUS = 'GET /api/repos/o/r/debug'
const CLONE = 'POST /api/repos/clone'
const fast = { pollIntervalMs: 1, pollTimeoutMs: 2000 }

afterEach(() => vi.unstubAllGlobals())

describe('openRepo', () => {
  it('opens an already-indexed repo without cloning', async () => {
    const calls = routes({ [STATUS]: [json(200, debug)] })
    const r = await openRepo('https://github.com/o/r', fast)
    expect(r).toMatchObject({ owner: 'o', repo: 'r', source: 'existing', counts: { nodes: debug.nodes, edges: debug.edges } })
    expect(calls).toEqual([STATUS])
  })

  it('clones when the graph is not loaded, sending the canonical URL', async () => {
    const calls = routes({ [STATUS]: [json(200, debugMissing)], [CLONE]: [cloneOk] })
    const phases: OpenPhase[] = []
    const r = await openRepo('o/r.git', { ...fast, onPhase: (p) => phases.push(p) })
    expect(r).toEqual({ owner: 'o', repo: 'r', source: 'cloned', counts: { nodes: 7, edges: 9 } })
    expect(calls).toEqual([STATUS, CLONE])
    expect(phases).toEqual(['checking', 'cloning'])
    const body = JSON.parse((fetch as ReturnType<typeof vi.fn>).mock.calls[1][1].body)
    expect(body).toEqual({ repo_url: 'https://github.com/o/r' })
  })

  it('rejects a malformed URL before any request', async () => {
    const calls = routes({})
    await expect(openRepo('nonsense', fast)).rejects.toMatchObject({ kind: 'validation' })
    expect(calls).toEqual([])
  })

  it('surfaces a clone failure message from the backend', async () => {
    routes({
      [STATUS]: [json(200, debugMissing)],
      [CLONE]: [json(500, { detail: 'Cmd(git) failed: repository not found' })],
    })
    await expect(openRepo('o/r', fast)).rejects.toMatchObject({
      kind: 'server',
      message: 'Cmd(git) failed: repository not found',
    })
  })

  it('does not clone when the status probe itself fails (backend down)', async () => {
    const calls = routes({ [STATUS]: [new Response('', { status: 502 })] })
    await expect(openRepo('o/r', fast)).rejects.toMatchObject({ kind: 'unreachable' })
    expect(calls).toEqual([STATUS])
  })

  it('recovers when the connection drops mid-clone but indexing finishes', async () => {
    routes({
      // 1st probe: not indexed. Polls after the drop: still not, not, then indexed.
      [STATUS]: [json(200, debugMissing), json(200, debugMissing), json(200, debugMissing), json(200, debug)],
      [CLONE]: [new TypeError('Failed to fetch')],
    })
    const phases: OpenPhase[] = []
    const r = await openRepo('o/r', { ...fast, onPhase: (p) => phases.push(p) })
    expect(r.source).toBe('recovered')
    expect(r.counts.nodes).toBe(debug.nodes)
    expect(phases).toEqual(['checking', 'cloning', 'recovering'])
  })

  it('gives up early when the backend stays unreachable after a drop', async () => {
    routes({
      [STATUS]: [json(200, debugMissing), new Response('', { status: 502 })],
      [CLONE]: [new TypeError('Failed to fetch')],
    })
    await expect(openRepo('o/r', { ...fast, maxUnreachable: 2 })).rejects.toMatchObject({ kind: 'unreachable' })
  })

  it('throws the original clone error when polling times out', async () => {
    routes({ [STATUS]: [json(200, debugMissing)], [CLONE]: [new TypeError('Failed to fetch')] })
    await expect(openRepo('o/r', { pollIntervalMs: 1, pollTimeoutMs: 20 })).rejects.toMatchObject({ kind: 'network' })
  })

  it('stops polling when aborted', async () => {
    routes({ [STATUS]: [json(200, debugMissing)], [CLONE]: [new TypeError('Failed to fetch')] })
    const ctl = new AbortController()
    const p = openRepo('o/r', { pollIntervalMs: 50, pollTimeoutMs: 5000, signal: ctl.signal })
    setTimeout(() => ctl.abort(), 20)
    await expect(p).rejects.toMatchObject({ name: 'AbortError' })
  })
})
