import Graph from 'graphology'
import { describe, expect, it } from 'vitest'
import type { NodeKind } from '../api/normalize'
import { graphResponseSchema } from '../api/schemas'
import fixture from '../api/__fixtures__/graph.json'
import { applyNodeColors, clusterKey, computeClusters, EXTERNAL_CLUSTER, getClusters, OTHER_CLUSTER, pathMatcher, ROOT_CLUSTER } from './clusters'
import { buildGraph, type RepoGraph } from './model'
import { CLUSTER_PALETTE, EXTERNAL_CLUSTER_COLOR, KIND_COLOR, OTHER_CLUSTER_COLOR } from './palette'

const make = (nodes: [string, NodeKind, string][]): RepoGraph => {
  const g: RepoGraph = new Graph({ type: 'directed', multi: false, allowSelfLoops: false })
  for (const [id, kind, file] of nodes)
    g.addNode(id, { label: id, kind, file, line: null, endLine: null, metrics: null, x: 0, y: 0, size: 1, selectedSize: 2, color: KIND_COLOR[kind] })
  return g
}

describe('clusterKey', () => {
  it.each([
    ['pkg/sub/deep/a.py', 'function', 2, 'pkg/sub'],
    ['pkg/sub/deep/a.py', 'function', 1, 'pkg'],
    ['pkg/sub/deep/a.py', 'function', 3, 'pkg/sub/deep'],
    ['pkg/a.py', 'module', 2, 'pkg'],
    ['main.py', 'module', 2, ROOT_CLUSTER],
    ['pkg\\sub\\a.py', 'class', 2, 'pkg/sub'],
    ['', 'external', 2, EXTERNAL_CLUSTER],
    ['os', 'external', 2, EXTERNAL_CLUSTER],
    ['pkg/a.py', 'function', 0, 'pkg'],
  ] as const)('%s (%s, depth %d) -> %s', (file, kind, depth, key) => {
    expect(clusterKey(file, kind, depth)).toBe(key)
  })
})

describe('computeClusters', () => {
  const g = make([
    ['a1', 'function', 'a/x.py'],
    ['a2', 'function', 'a/y.py'],
    ['a3', 'module', 'a/y.py'],
    ['b1', 'function', 'b/x.py'],
    ['b2', 'function', 'b/x.py'],
    ['c1', 'class', 'c/x.py'],
    ['r1', 'module', 'main.py'],
    ['e1', 'external', ''],
  ])

  it('ranks clusters by size then name and gives every node exactly one cluster', () => {
    const c = computeClusters(g, 2)
    expect(c.list.map((x) => [x.key, x.ids.length])).toEqual([
      ['a', 3],
      ['b', 2],
      [ROOT_CLUSTER, 1],
      ['c', 1],
      [EXTERNAL_CLUSTER, 1],
    ])
    expect(c.byNode.size).toBe(g.order)
    expect(c.list.slice(0, 4).map((x) => x.color)).toEqual(CLUSTER_PALETTE.slice(0, 4))
    expect(c.color.get(EXTERNAL_CLUSTER)).toBe(EXTERNAL_CLUSTER_COLOR)
  })

  it('folds the long tail into "other" while keeping externals separate', () => {
    const c = computeClusters(g, 2, 2)
    expect(c.list.map((x) => x.key)).toEqual(['a', OTHER_CLUSTER, EXTERNAL_CLUSTER])
    expect(c.list[1].ids.sort()).toEqual(['b1', 'b2', 'c1', 'r1'])
    expect(c.color.get(OTHER_CLUSTER)).toBe(OTHER_CLUSTER_COLOR)
    expect(c.byNode.get('c1')).toBe(OTHER_CLUSTER)
  })

  it('is deterministic across rebuilds of the same payload', () => {
    const data = graphResponseSchema.parse(fixture)
    const one = computeClusters(buildGraph(data, 'tiangolo', 'fastapi').graph)
    const two = computeClusters(buildGraph(data, 'tiangolo', 'fastapi').graph)
    expect(one.list.map((c) => [c.key, c.color, c.ids.length])).toEqual(two.list.map((c) => [c.key, c.color, c.ids.length]))
    expect(one.list.length).toBeGreaterThan(1)
  })

  it('caches per graph and depth', () => {
    expect(getClusters(g, 2)).toBe(getClusters(g, 2))
    expect(getClusters(g, 1)).not.toBe(getClusters(g, 2))
  })
})

describe('applyNodeColors', () => {
  it('recolours by package and restores kind colours without touching positions', () => {
    const g = make([
      ['a1', 'function', 'a/x.py'],
      ['b1', 'class', 'b/x.py'],
    ])
    g.setNodeAttribute('a1', 'x', 42)
    const c = computeClusters(g)
    applyNodeColors(g, 'package', c)
    expect(g.getNodeAttribute('a1', 'color')).toBe(c.color.get('a'))
    expect(g.getNodeAttribute('b1', 'color')).toBe(c.color.get('b'))
    applyNodeColors(g, 'kind', c)
    expect(g.getNodeAttribute('a1', 'color')).toBe(KIND_COLOR.function)
    expect(g.getNodeAttribute('b1', 'color')).toBe(KIND_COLOR.class)
    expect(g.getNodeAttribute('a1', 'x')).toBe(42)
  })
})

describe('pathMatcher', () => {
  it('matches case-insensitively with either slash and is null when empty', () => {
    expect(pathMatcher('  ')).toBeNull()
    const m = pathMatcher('Pkg\\Sub')!
    expect(m('pkg/sub/a.py')).toBe(true)
    expect(m('pkg/other.py')).toBe(false)
  })
})
