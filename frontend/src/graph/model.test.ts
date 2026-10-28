import fs from 'node:fs'
import { beforeAll, describe, expect, it } from 'vitest'
import { askResponseSchema, graphResponseSchema, type GraphResponse } from '../api/schemas'
import { parseLineRange, toRepoRelativePath } from '../api/normalize'
import { buildGraph, createSearch, createSymbolIndex, describeNeighbors, inferEdgeKind, parseNodeId } from './model'
import fixture from '../api/__fixtures__/graph.json'
import askFixture from '../api/__fixtures__/ask.json'

const R = 'C:\\Users\\x\\data\\repositories\\o\\r\\'
const node = (id: string, label: string, type: string) => ({ id, data: { label, type }, position: { x: 1, y: 2 } })
const edge = (id: string, source: string, target: string, animated = false) => ({
  id,
  source,
  target,
  animated,
  style: { stroke: animated ? '#2dd4bf' : '#3f3f46' },
})

describe('parseNodeId', () => {
  it('splits a Windows path id using the label', () => {
    expect(parseNodeId(`${R}a.py:Foo.bar:41`, 'Foo.bar')).toEqual({ file: `${R}a.py`, row: 41 })
  })

  it('handles modules, whose id repeats the path', () => {
    const p = `${R}a.py`
    expect(parseNodeId(`${p}:${p}:0`, p)).toEqual({ file: p, row: 0 })
  })

  it('treats ids without a trailing row (shadow modules, externals) as the file itself', () => {
    expect(parseNodeId(`${R}a.py`, `${R}a.py`)).toEqual({ file: `${R}a.py`, row: null })
    expect(parseNodeId('os', 'os')).toEqual({ file: 'os', row: null })
  })
})

describe('inferEdgeKind', () => {
  it.each([
    [true, 'function', 'function', 'a', 'b', 'calls'],
    [false, 'module', 'module', 'a.py', 'b.py', 'imports'],
    [false, 'module', 'external', 'a.py', 'os', 'imports'],
    [false, 'class', 'function', 'Foo', 'Foo.bar', 'defines'],
    [false, 'class', 'class', 'Child', 'Base', 'inherits'],
    [false, 'class', 'function', 'Foo', 'other', 'other'],
  ] as const)('%s %s->%s (%s,%s) is %s', (animated, s, t, sl, tl, expected) => {
    expect(inferEdgeKind(animated, s, t, sl, tl)).toBe(expected)
  })

  it.each([
    ['defines', 'module', 'function', 'a.py', 'f', 'defines'],
    ['defines', 'function', 'function', 'outer', 'outer.inner', 'defines'],
    ['imports', 'module', 'function', 'a.py', 'f', 'imports'],
    ['calls', 'module', 'function', 'a.py', 'main', 'calls'],
    ['inherits', 'class', 'class', 'A', 'B', 'inherits'],
  ] as const)('backend type %s wins over endpoint inference (%s->%s)', (type, s, t, sl, tl, expected) => {
    expect(inferEdgeKind(false, s, t, sl, tl, type)).toBe(expected)
  })

  it('ignores an unknown or missing backend type and falls back to inference', () => {
    expect(inferEdgeKind(true, 'function', 'function', 'a', 'b', 'weird')).toBe('calls')
    expect(inferEdgeKind(false, 'module', 'module', 'a.py', 'b.py', null)).toBe('imports')
    expect(inferEdgeKind(false, 'module', 'module', 'a.py', 'b.py', undefined)).toBe('imports')
  })
})

describe('buildGraph with typed edges', () => {
  const f = `${R}a.py`
  const typed = (type?: string) =>
    graphResponseSchema.parse({
      nodes: [node(`${f}:${f}:0`, f, 'module'), node(`${f}:main:2`, 'main', 'function_definition')],
      edges: [{ ...edge('e1', `${f}:${f}:0`, `${f}:main:2`), ...(type ? { type } : {}) }],
    })

  it('uses the backend edge type (module -> function is defines, not imports)', () => {
    const { stats } = buildGraph(typed('defines'), 'o', 'r')
    expect(stats.byEdgeKind).toMatchObject({ defines: 1, imports: 0 })
  })

  it('still accepts graphs without an edge type', () => {
    const { stats } = buildGraph(typed(), 'o', 'r')
    expect(stats.byEdgeKind).toMatchObject({ imports: 1, defines: 0 })
  })
})

describe('buildGraph', () => {
  it('builds the real fixture with colours, sizes and no dangling edges', () => {
    const data = graphResponseSchema.parse(fixture)
    const { graph, stats } = buildGraph(data, 'psf', 'requests')
    expect(stats.nodes).toBe(graph.order)
    expect(stats.edges).toBe(graph.size)
    graph.forEachNode((_id, a) => {
      expect(a.size).toBeGreaterThan(0)
      expect(a.color).toMatch(/^#/)
      expect(a.file).not.toMatch(/\\|^[A-Za-z]:/)
    })
  })

  it('folds a path-only module node into its entity and re-points its edges', () => {
    const f = `${R}a.py`
    const data: GraphResponse = {
      nodes: [
        node(f, f, 'module'), // shadow created by the import edge
        node(`${f}:${f}:0`, f, 'module'), // the real module entity
        node('os', 'os', 'external_module'),
        node(`${f}:run:3`, 'run', 'function_definition'),
      ],
      edges: [edge('e1', f, 'os')],
    }
    const { graph, stats } = buildGraph(data, 'o', 'r')
    expect(stats.mergedModules).toBe(1)
    expect(graph.hasNode(f)).toBe(false)
    expect(graph.hasDirectedEdge(`${f}:${f}:0`, 'os')).toBe(true)
    expect(graph.getNodeAttributes(`${f}:${f}:0`)).toMatchObject({ label: 'a.py', kind: 'module', file: 'a.py', line: null })
    expect(graph.getNodeAttributes(`${f}:run:3`)).toMatchObject({ file: 'a.py', line: 4 }) // row 3 -> line 4
    expect(stats.byEdgeKind.imports).toBe(1)
  })

  it('folds the path-only node even when the module entity does not start at row 0 (leading blank lines)', () => {
    // tree-sitter's module node starts at the first statement, so the entity id ends in that row, e.g. :2
    const f = `${R}tutorial001.py`
    const entity = `${f}:${f}:2`
    const data: GraphResponse = {
      nodes: [node(f, f, 'module'), node(entity, f, 'module'), node('fastapi', 'fastapi', 'external_module')],
      edges: [edge('e1', f, 'fastapi')],
    }
    const { graph, stats } = buildGraph(data, 'o', 'r')
    expect(stats.mergedModules).toBe(1)
    expect(graph.order).toBe(2)
    expect(graph.getNodeAttribute(entity, 'label')).toBe('tutorial001.py') // not the absolute path
    expect(graph.hasDirectedEdge(entity, 'fastapi')).toBe(true)
  })

  it('treats a module entity as a module even when the endpoint rewrote its type to "class" (name contains "class")', () => {
    const f = `${R}test_custom_route_class.py`
    const entity = `${f}:${f}:0`
    const data: GraphResponse = {
      nodes: [node(f, f, 'module'), node(entity, f, 'class'), node('os', 'os', 'external_module')],
      edges: [edge('e1', f, 'os')],
    }
    const { graph, stats } = buildGraph(data, 'o', 'r')
    expect(stats.mergedModules).toBe(1)
    expect(graph.getNodeAttributes(entity)).toMatchObject({ kind: 'module', label: 'test_custom_route_class.py', line: null })
    expect(graph.hasDirectedEdge(entity, 'os')).toBe(true)
  })

  it('keeps the more informative kind when merging produces parallel edges', () => {
    const f = `${R}a.py`
    const ent = `${f}:${f}:0`
    const data: GraphResponse = {
      nodes: [node(f, f, 'module'), node(ent, f, 'module'), node('os', 'os', 'external_module')],
      edges: [edge('e1', f, 'os'), edge('e2', ent, 'os', true)],
    }
    const { graph, stats } = buildGraph(data, 'o', 'r')
    expect(graph.size).toBe(1)
    expect(graph.getEdgeAttribute(graph.edges()[0], 'kind')).toBe('calls')
    expect(stats.byEdgeKind).toMatchObject({ calls: 1, imports: 0 })
  })

  it('drops dangling edges and self loops; treats the heuristic "class" type on a dotted name as a method', () => {
    const data: GraphResponse = {
      nodes: [node('a', 'A', 'class_definition'), node('x', 'T.test_subclass', 'class')],
      edges: [edge('e1', 'a', 'missing'), edge('e2', 'a', 'a'), edge('e3', 'a', 'x')],
    }
    const { graph, stats } = buildGraph(data, 'o', 'r')
    expect(graph.size).toBe(1)
    expect(graph.getNodeAttribute('x', 'kind')).toBe('function')
    expect(stats.byEdgeKind.defines).toBe(0) // 'T.test_subclass' does not start with 'A.'
  })
})

describe('createSearch', () => {
  const data: GraphResponse = {
    nodes: [
      node('1', 'Session', 'class_definition'),
      node('2', 'Session.send', 'function_definition'),
      node('3', 'session_hooks', 'function_definition'),
      node('4', 'test_session', 'function_definition'),
      node('5', 'unrelated', 'function_definition'),
    ],
    edges: [edge('e', '2', '1')],
  }
  const search = createSearch(buildGraph(data, 'o', 'r').graph)

  it('ranks exact, then prefix, then word-start, then substring', () => {
    expect(search('session')).toEqual(['1', '2', '3', '4'])
  })

  it('ranks a project symbol above a better-connected external module with the same name', () => {
    const data: GraphResponse = {
      nodes: [
        node('ext', 'fastapi', 'external_module'),
        node('cls', 'FastAPI', 'class_definition'),
        node('f1', 'a', 'function_definition'),
        node('f2', 'b', 'function_definition'),
      ],
      edges: [edge('e1', 'f1', 'ext'), edge('e2', 'f2', 'ext')], // the external has the higher degree
    }
    const s = createSearch(buildGraph(data, 'o', 'r').graph)
    expect(s('fastapi')).toEqual(['cls', 'ext'])
    expect(s('FastAPI')).toEqual(['cls', 'ext'])
  })

  it('is case-insensitive, empty-safe and limited', () => {
    expect(search('SESSION.SEND')).toEqual(['2'])
    expect(search('   ')).toEqual([])
    expect(search('s', 2)).toHaveLength(2)
  })

  describe('file paths', () => {
    const routes = `${R}pkg\\api\\routes.py`
    const models = `${R}pkg\\db\\models.py`
    const pathData: GraphResponse = {
      nodes: [
        node(`${routes}:${routes}:0`, routes, 'module'),
        node(`${models}:${models}:0`, models, 'module'),
        node(`${routes}:handler:3`, 'handler', 'function_definition'),
        node('ext', 'api', 'external_module'),
      ],
      edges: [],
    }
    const s = createSearch(buildGraph(pathData, 'o', 'r').graph)

    it('finds module nodes by directory and by full path', () => {
      expect(s('pkg/api')).toEqual([`${routes}:${routes}:0`])
      expect(s('pkg/db/models.py')).toEqual([`${models}:${models}:0`])
      expect(s('pkg/')).toHaveLength(2)
    })

    it('does not match symbols by the path of their file', () => {
      expect(s('pkg/api')).not.toContain(`${routes}:handler:3`)
    })

    it('ranks a label match above a path-only match', () => {
      expect(s('api')).toEqual(['ext', `${routes}:${routes}:0`])
    })

    it('returns nothing for an unknown path', () => {
      expect(s('nope/missing')).toEqual([])
    })
  })
})

describe('buildGraph metrics', () => {
  it('keeps end_line and metrics when present and null when absent', () => {
    const f = `${R}a.py`
    const data: GraphResponse = {
      nodes: [
        { ...node(`${f}:run:3`, 'run', 'function_definition'), data: { label: 'run', type: 'function_definition', end_line: 9, metrics: { complexity: 2, tokens: 14, loc: 6 } } },
        node(`${f}:old:20`, 'old', 'function_definition'),
      ],
      edges: [],
    }
    const { graph } = buildGraph(data, 'o', 'r')
    expect(graph.getNodeAttributes(`${f}:run:3`)).toMatchObject({ endLine: 9, metrics: { complexity: 2, tokens: 14, loc: 6 } })
    expect(graph.getNodeAttributes(`${f}:old:20`)).toMatchObject({ endLine: null, metrics: null })
  })
})

describe('createSymbolIndex', () => {
  const f = `${R}a.py`
  const g = `${R}b.py`
  const data: GraphResponse = {
    nodes: [
      node(`${f}:${f}:0`, f, 'module'),
      node(`${f}:run:9`, 'run', 'function_definition'),
      node(`${f}:run:40`, 'run', 'function_definition'), // redefined later in the same file
      node(`${g}:run:3`, 'run', 'function_definition'),
      node(`${g}:Only.here:5`, 'Only.here', 'function_definition'),
    ],
    edges: [],
  }
  const { graph } = buildGraph(data, 'o', 'r')
  const resolve = createSymbolIndex(graph)

  it('resolves by file, name and start line', () => {
    expect(resolve({ symbol: 'run', file: 'a.py', startLine: 10 })).toBe(`${f}:run:9`)
    expect(resolve({ symbol: 'run', file: 'a.py', startLine: 41 })).toBe(`${f}:run:40`)
    expect(resolve({ symbol: 'run', file: 'b.py', startLine: 4 })).toBe(`${g}:run:3`)
  })

  it('takes the closest definition when the line is slightly off', () => {
    expect(resolve({ symbol: 'run', file: 'a.py', startLine: 38 })).toBe(`${f}:run:40`)
  })

  it('resolves a module reported by its full path', () => {
    expect(resolve({ symbol: f, file: 'a.py', startLine: 1 })).toBe(`${f}:${f}:0`)
  })

  it('falls back to a unique name when the file does not match, and refuses ambiguous ones', () => {
    expect(resolve({ symbol: 'Only.here', file: 'wrong.py', startLine: 1 })).toBe(`${g}:Only.here:5`)
    expect(resolve({ symbol: 'run', file: 'wrong.py', startLine: 1 })).toBeNull()
    expect(resolve({ symbol: 'missing', file: 'a.py', startLine: 1 })).toBeNull()
  })
})

describe('describeNeighbors', () => {
  it('groups by relationship and direction', () => {
    const data: GraphResponse = {
      nodes: [node('f', 'f', 'function_definition'), node('g', 'g', 'function_definition'), node('h', 'h', 'function_definition')],
      edges: [edge('e1', 'f', 'g', true), edge('e2', 'h', 'f', true)],
    }
    const { graph } = buildGraph(data, 'o', 'r')
    expect(describeNeighbors(graph, 'f')).toEqual([
      { key: 'out:calls', title: 'Calls', ids: ['g'] },
      { key: 'in:calls', title: 'Called by', ids: ['h'] },
    ])
  })
})

// Contract check against a real full-size graph captured from the backend (not committed).
//   RG_FULL_GRAPH=path/to/graph.json RG_FULL_REPO=psf/requests npm test
describe.skipIf(!process.env.RG_FULL_GRAPH)('real full graph', () => {
  const [owner, repo] = (process.env.RG_FULL_REPO ?? 'psf/requests').split('/')
  let data: GraphResponse
  let built: ReturnType<typeof buildGraph>
  beforeAll(() => {
    data = graphResponseSchema.parse(JSON.parse(fs.readFileSync(process.env.RG_FULL_GRAPH!, 'utf8')))
    built = buildGraph(data, owner, repo)
  })

  it('merges the duplicate module nodes', () => {
    const { stats } = built
    expect(stats.mergedModules).toBeGreaterThan(0)
    expect(stats.nodes).toBe(data.nodes.length - stats.mergedModules)
  })

  it('leaves no path-only duplicates and no node labelled with an absolute path', () => {
    const { graph } = built
    const bad: string[] = []
    graph.forEachNode((id, a) => {
      if (/^[A-Za-z]:[\\/]|^\//.test(a.label)) bad.push(a.label)
      if (a.kind === 'module' && !a.file.endsWith(a.label)) bad.push(`${a.label} (file ${a.file})`)
      if (a.kind !== 'module' && a.kind !== 'external' && /\.py$/.test(a.label)) bad.push(`${a.label} typed ${a.kind}`)
      void id
    })
    expect(bad.slice(0, 5)).toEqual([])
  })

  it('resolves every source of a real /ask answer to the node it describes', () => {
    if (owner !== 'psf' || repo !== 'requests') return // the fixture answer is about psf/requests
    const ask = askResponseSchema.parse(askFixture)
    const resolve = createSymbolIndex(built.graph)
    const bad: string[] = []
    for (const s of ask.sources ?? []) {
      const range = parseLineRange(s.lines)
      const id = resolve({ symbol: s.symbol, file: toRepoRelativePath(s.file, owner, repo), startLine: range ? range.startLine : null })
      if (!id) bad.push(`unresolved: ${s.symbol}`)
      else if (built.graph.getNodeAttribute(id, 'label') !== s.symbol) bad.push(`wrong node for ${s.symbol}`)
      else if (range && built.graph.getNodeAttribute(id, 'line') !== range.startLine) bad.push(`wrong line for ${s.symbol}`)
    }
    expect(bad).toEqual([])
    expect(ask.sources!.length).toBeGreaterThan(5)
  })

  it('classifies (almost) every edge', () => {
    const { stats } = built
    console.log('nodes', stats.byKind, 'edges', stats.byEdgeKind)
    expect(stats.byEdgeKind.other / stats.edges).toBeLessThan(0.02)
    expect(stats.byEdgeKind.calls).toBeGreaterThan(0)
  })

  it('gives every non-external node a repo-relative file, functions and classes a line', () => {
    let bad = 0
    built.graph.forEachNode((_id, a) => {
      if (a.kind !== 'external' && (!a.file || /^[A-Za-z]:|\\/.test(a.file))) bad++
      if ((a.kind === 'function' || a.kind === 'class') && a.line === null) bad++
    })
    expect(bad).toBe(0)
  })
})
