import { describe, expect, it } from 'vitest'
import type { SearchHit } from '../api/normalize'
import type { GraphResponse } from '../api/schemas'
import { buildGraph, mergeSearchResults, traceFrom } from './model'

const fn = (id: string) => ({ id, data: { label: id, type: 'function_definition' }, position: { x: 0, y: 0 } })
const call = (s: string, t: string) => ({ id: `${s}>${t}`, source: s, target: t, animated: true, style: { stroke: '#2dd4bf' } })
const imp = (s: string, t: string) => ({ id: `${s}>${t}`, source: s, target: t, animated: false, style: { stroke: '#3f3f46' } })

// a -> b -> c -> d,  a -> e,  d -> a (cycle),  x -(non-call)-> a
const data: GraphResponse = {
  nodes: ['a', 'b', 'c', 'd', 'e', 'x'].map(fn),
  edges: [call('a', 'b'), call('b', 'c'), call('c', 'd'), call('a', 'e'), call('d', 'a'), imp('x', 'a')],
}
const { graph } = buildGraph(data, 'o', 'r')

describe('traceFrom', () => {
  it('walks callees breadth-first, seed first, and stops at maxDepth', () => {
    expect(traceFrom(graph, 'a', 'out', { maxDepth: 1 }).ids).toEqual(['a', 'b', 'e'])
    expect(traceFrom(graph, 'a', 'out', { maxDepth: 2 }).ids).toEqual(['a', 'b', 'e', 'c'])
    expect(traceFrom(graph, 'a', 'out', { maxDepth: 9 }).ids).toEqual(['a', 'b', 'e', 'c', 'd'])
  })

  it('walks callers when the direction is "in"', () => {
    expect(traceFrom(graph, 'c', 'in', { maxDepth: 1 }).ids).toEqual(['c', 'b'])
    expect(traceFrom(graph, 'c', 'in', { maxDepth: 3 }).ids).toEqual(['c', 'b', 'a', 'd'])
  })

  it('terminates on cycles and never repeats a node', () => {
    const t = traceFrom(graph, 'a', 'out', { maxDepth: 50 })
    expect(new Set(t.ids).size).toBe(t.ids.length)
  })

  it('follows only the requested edge kinds', () => {
    expect(traceFrom(graph, 'a', 'in', { maxDepth: 2 }).ids).toEqual(['a', 'd', 'c']) // x -> a is not a call (classified "other")
    expect(traceFrom(graph, 'a', 'in', { maxDepth: 1, kinds: ['calls', 'other'] }).ids).toEqual(['a', 'd', 'x'])
  })

  it('caps the result and reports truncation, but not when everything fit', () => {
    const capped = traceFrom(graph, 'a', 'out', { maxDepth: 9, maxNodes: 3 })
    expect(capped.ids).toHaveLength(3)
    expect(capped.truncated).toBe(true)
    expect(traceFrom(graph, 'a', 'out', { maxDepth: 9, maxNodes: 5 }).truncated).toBe(false)
    expect(traceFrom(graph, 'a', 'out', { maxDepth: 1, maxNodes: 3 }).truncated).toBe(false)
  })

  it('is empty for an unknown node and trivial for a node with no calls', () => {
    expect(traceFrom(graph, 'nope', 'out')).toEqual({ ids: [], truncated: false })
    expect(traceFrom(graph, 'e', 'out').ids).toEqual(['e'])
  })
})

describe('mergeSearchResults', () => {
  const hit = (name: string, file: string, startLine: number): SearchHit => ({
    id: `${file}:${name}`, name, type: 'function_definition', kind: 'function', file, startLine, endLine: startLine + 1, distance: 0.5, document: '',
  })
  const resolve = ({ symbol }: { symbol: string }) => (symbol === 'ghost' ? null : `id:${symbol}`)

  it('drops hits already found by name, hits that are not in the graph, and duplicates', () => {
    const out = mergeSearchResults(['id:a'], [hit('a', 'f.py', 1), hit('b', 'f.py', 2), hit('ghost', 'f.py', 3), hit('b', 'f.py', 2), hit('c', 'g.py', 4)], resolve)
    expect(out.map((r) => r.id)).toEqual(['id:b', 'id:c'])
  })

  it('keeps the backend relevance order', () => {
    const out = mergeSearchResults([], [hit('z', 'f.py', 1), hit('m', 'f.py', 2), hit('a', 'f.py', 3)], resolve)
    expect(out.map((r) => r.hit.name)).toEqual(['z', 'm', 'a'])
  })
})
