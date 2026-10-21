// Live check that the client-side graph logic agrees with the backend. Skipped unless RG_LIVE=1 (see
// src/api/live.test.ts for how to start the stack). Uses an already-indexed repo (default psf/requests).
import { beforeAll, describe, expect, it, vi } from 'vitest'
import { apiRequest } from '../api/client'
import { getGraph, getSymbolNeighbors, searchSymbols } from '../api/endpoints'
import { debugResponseSchema } from '../api/schemas'
import { getGraphModel, type GraphModel } from './built'
import { mergeSearchResults, traceFrom } from './model'

const live = process.env.RG_LIVE === '1'
const base = process.env.RG_BASE ?? 'http://localhost:5175'
const [owner, repo] = (process.env.RG_REPO ?? 'psf/requests').split('/')
const basename = (s: string) => s.split(/[\\/]/).pop() || s

describe.skipIf(!live)('live: client graph logic agrees with the backend', () => {
  let model: GraphModel

  beforeAll(async () => {
    const realFetch = globalThis.fetch
    vi.stubGlobal('fetch', (input: string, init?: RequestInit) => realFetch(input.startsWith('/') ? base + input : input, init))
    model = getGraphModel(await getGraph(owner, repo), owner, repo)
  })

  it('direct callers and callees of sampled functions match /query', async () => {
    const { graph } = model
    const labelCount = new Map<string, number>()
    graph.forEachNode((_id, a) => labelCount.set(a.label, (labelCount.get(a.label) ?? 0) + 1))
    // names are not unique, and /query resolves a name to one node; only compare where that is unambiguous
    const sample: string[] = []
    graph.forEachNode((id, a) => {
      if (a.kind === 'function' && labelCount.get(a.label) === 1 && graph.degree(id) > 0 && sample.length < 40 && sample.length * 17 <= graph.order) sample.push(id)
    })
    const strided = sample.filter((_id, i) => i % 2 === 0).slice(0, 25)
    expect(strided.length).toBeGreaterThan(10)

    const mismatches: string[] = []
    for (const id of strided) {
      const label = graph.getNodeAttribute(id, 'label')
      const local = (ids: string[]) => new Set(ids.map((n) => basename(graph.getNodeAttribute(n, 'label'))))
      const remote = await getSymbolNeighbors(owner, repo, label)
      // /query lists call edges only; the graph also holds imports, defines and inherits
      const callers = local(graph.inEdges(id).filter((e) => graph.getEdgeAttribute(e, 'kind') === 'calls').map((e) => graph.source(e)))
      const callees = local(graph.outEdges(id).filter((e) => graph.getEdgeAttribute(e, 'kind') === 'calls').map((e) => graph.target(e)))
      const same = (a: Set<string>, b: string[]) => a.size === new Set(b.map(basename)).size && b.every((x) => a.has(basename(x)))
      if (!same(callers, remote.callers) || !same(callees, remote.callees)) {
        mismatches.push(`${label}: callers ${[...callers].length}/${remote.callers.length}, callees ${[...callees].length}/${remote.callees.length}`)
      }
    }
    expect(mismatches).toEqual([])
  }, 60_000)

  it.each(['who calls Session.send', 'who calls Session.request', 'how does Session.send work', 'what inherits from BaseAdapter'])(
    'traceFrom reproduces the backend BFS for "%s"',
    async (question) => {
      const res = await apiRequest(`/repos/${owner}/${repo}/debug`, debugResponseSchema, { params: { question } })
      if ('error' in res || !res.seed_node_id || !res.bfs_path) throw new Error('backend did not resolve a seed')
      const direction = res.traversal_direction === 'in' ? 'in' : 'out'
      const { graph } = model
      expect(graph.hasNode(res.seed_node_id)).toBe(true)

      const mine = traceFrom(graph, res.seed_node_id, direction, { maxDepth: 4, maxNodes: 15, kinds: ['calls', 'inherits', 'defines'] })
      const names = mine.ids.map((id) => basename(graph.getNodeAttribute(id, 'label')))
      const theirs = res.bfs_path.map(basename)

      expect(names[0]).toBe(theirs[0]) // same seed
      expect(names.length).toBe(theirs.length) // same size, including when both hit the 15-node cap
      if (theirs.length < 15) expect(new Set(names)).toEqual(new Set(theirs)) // complete walks must be identical
    },
    30_000,
  )

  it.each(['session retries', 'parse a url', 'cookie handling', 'follow redirects', 'proxy settings', 'authentication'])(
    'semantic search hits for "%s" resolve to graph nodes',
    async (query) => {
      const hits = await searchSymbols(owner, repo, query)
      expect(hits.length).toBeGreaterThan(0)
      const related = mergeSearchResults([], hits, model.resolveSymbol)
      const unresolved = hits.filter((h) => !related.some((r) => r.hit.id === h.id)).map((h) => `${h.name} (${h.file}:${h.startLine})`)
      expect(unresolved).toEqual([])
      for (const r of related) expect(model.graph.hasNode(r.id)).toBe(true)
    },
    30_000,
  )
})
