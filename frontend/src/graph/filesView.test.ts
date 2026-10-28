import Graph from 'graphology'
import { describe, expect, it } from 'vitest'
import type { NodeKind } from '../api/normalize'
import { graphResponseSchema } from '../api/schemas'
import fixture from '../api/__fixtures__/graph.json'
import { buildFilesGraph, describeFileNeighbors, getFilesGraph } from './filesView'
import { buildGraph, type RepoGraph } from './model'
import { KIND_COLOR, type EdgeKind } from './palette'

const make = (nodes: [string, NodeKind, string, number?][], edges: [string, string, EdgeKind][]): RepoGraph => {
  const g: RepoGraph = new Graph({ type: 'directed', multi: false, allowSelfLoops: false })
  for (const [id, kind, file, x = 0] of nodes)
    g.addNode(id, { label: id, kind, file, line: null, endLine: null, metrics: null, x, y: 0, size: 1, selectedSize: 2, color: KIND_COLOR[kind] })
  for (const [s, t, kind] of edges) g.addDirectedEdge(s, t, { kind, size: 1, opacity: 1, color: '#000' })
  return g
}

const full = make(
  [
    ['A', 'module', 'pkg/a.py', 0],
    ['a.f', 'function', 'pkg/a.py', 10],
    ['a.g', 'function', 'pkg/a.py', 20],
    ['B', 'module', 'pkg/b.py'],
    ['b.h', 'function', 'pkg/b.py'],
    ['Orphan', 'function', 'gone.py'],
    ['os', 'external', ''],
  ],
  [
    ['A', 'a.f', 'defines'],
    ['A', 'a.g', 'defines'],
    ['a.f', 'a.g', 'calls'],
    ['A', 'B', 'imports'],
    ['a.f', 'b.h', 'calls'],
    ['a.g', 'b.h', 'calls'],
    ['b.h', 'a.f', 'calls'],
    ['A', 'os', 'imports'],
    ['B', 'os', 'imports'],
    ['Orphan', 'a.f', 'calls'],
  ],
)

describe('buildFilesGraph', () => {
  const { graph, stats, fileOf } = buildFilesGraph(full)

  it('keeps one node per module plus externals, reusing the module ids', () => {
    expect(graph.nodes().sort()).toEqual(['A', 'B', 'os'])
    expect(stats.byKind.module).toBe(2)
    expect(stats.byKind.external).toBe(1)
    expect(fileOf('a.g')).toBe('A')
    expect(fileOf('os')).toBe('os')
    expect(fileOf('Orphan')).toBeNull()
    expect(fileOf('missing')).toBeNull()
  })

  it('weights each file pair by the number of cross-file edges and drops intra-file ones', () => {
    expect(graph.getEdgeAttribute(graph.directedEdge('A', 'B')!, 'weight')).toBe(3)
    expect(graph.getEdgeAttribute(graph.directedEdge('B', 'A')!, 'weight')).toBe(1)
    expect(graph.getEdgeAttribute(graph.directedEdge('A', 'os')!, 'weight')).toBe(1)
    expect(graph.hasDirectedEdge('A', 'A')).toBe(false)
    expect(graph.size).toBe(4)
  })

  it('labels a pair with its strongest kind', () => {
    expect(graph.getEdgeAttribute(graph.directedEdge('A', 'B')!, 'kind')).toBe('calls')
    expect(graph.getEdgeAttribute(graph.directedEdge('A', 'os')!, 'kind')).toBe('imports')
    expect(stats.byEdgeKind).toMatchObject({ calls: 2, imports: 2 })
  })

  it('seeds each file at the centroid of its symbols and sizes it by symbol count', () => {
    expect(graph.getNodeAttribute('A', 'x')).toBe(10)
    expect(graph.getNodeAttribute('A', 'size')).toBeGreaterThan(graph.getNodeAttribute('B', 'size'))
    expect(graph.getNodeAttribute('A', 'label')).toBe('a.py')
  })

  it('lists dependencies and users by weight', () => {
    expect(describeFileNeighbors(graph, 'A')).toEqual([
      { key: 'out:files', title: 'Depends on', ids: ['B', 'os'] },
      { key: 'in:files', title: 'Used by', ids: ['B'] },
    ])
    expect(describeFileNeighbors(graph, 'os')).toEqual([{ key: 'in:files', title: 'Used by', ids: ['A', 'B'] }])
  })

  it('is cached per full graph', () => {
    expect(getFilesGraph(full)).toBe(getFilesGraph(full))
  })
})

describe('files view of a real payload', () => {
  it('has one node per module entity and every edge crosses files', () => {
    const built = buildGraph(graphResponseSchema.parse(fixture), 'tiangolo', 'fastapi')
    const files = buildFilesGraph(built.graph)
    expect(files.stats.byKind.module).toBe(built.stats.byKind.module)
    files.graph.forEachEdge((_e, a, s, t) => {
      expect(s).not.toBe(t)
      expect(a.weight).toBeGreaterThanOrEqual(1)
    })
    let total = 0
    files.graph.forEachEdge((_e, a) => (total += a.weight ?? 0))
    let cross = 0
    built.graph.forEachEdge((_e, _a, s, t) => {
      const fs = files.fileOf(s)
      const ft = files.fileOf(t)
      if (fs && ft && fs !== ft) cross++
    })
    expect(total).toBe(cross)
  })
})
