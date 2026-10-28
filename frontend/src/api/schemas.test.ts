import { describe, expect, it } from 'vitest'
import {
  askResponseSchema,
  debugResponseSchema,
  graphNodeSchema,
  graphResponseSchema,
  healthSchema,
  nodeDetailSchema,
  searchResponseSchema,
  sourceResponseSchema,
  symbolResponseSchema,
  treeNodeSchema,
} from './schemas'
import nodeFixture from './__fixtures__/node.json'
import nodeModuleFixture from './__fixtures__/node_module.json'
import treeFixture from './__fixtures__/tree.json'
import sourceFixture from './__fixtures__/source.json'
import ask from './__fixtures__/ask.json'
import askNoContext from './__fixtures__/ask_no_context.json'
import debug from './__fixtures__/debug.json'
import debugMissing from './__fixtures__/debug_missing.json'
import debugQuestion from './__fixtures__/debug_question.json'
import graph from './__fixtures__/graph.json'
import health from './__fixtures__/health.json'
import query from './__fixtures__/query.json'
import search from './__fixtures__/search.json'

// The fixtures are real responses captured from the running backend (psf/requests).
describe('response schemas accept real backend responses', () => {
  it.each([
    ['health', healthSchema, health],
    ['graph', graphResponseSchema, graph],
    ['query', symbolResponseSchema, query],
    ['search', searchResponseSchema, search],
    ['debug', debugResponseSchema, debug],
    ['debug?question', debugResponseSchema, debugQuestion],
    ['debug (not loaded)', debugResponseSchema, debugMissing],
    ['ask', askResponseSchema, ask],
    ['ask (no context)', askResponseSchema, askNoContext],
  ])('%s', (_name, schema, fixture) => {
    expect(schema.safeParse(fixture).success).toBe(true)
  })
})

// source.json, node.json and node_module.json are written by hand to the shapes documented for H1
// (docs/backend-improvements.md); replace them with captured responses once a repo is re-indexed with schema 3.
describe('H1 response schemas', () => {
  it.each([
    ['source', sourceResponseSchema, sourceFixture],
    ['node', nodeDetailSchema, nodeFixture],
    ['node (module)', nodeDetailSchema, nodeModuleFixture],
  ])('%s', (_name, schema, fixture) => {
    expect(schema.safeParse(fixture).success).toBe(true)
  })

  it('accepts a node without metrics and one with null file and lines (external module)', () => {
    expect(nodeDetailSchema.safeParse({ id: 'os', name: 'os', file: null, start_line: null, end_line: null, metrics: null }).success).toBe(true)
  })

  it('graph nodes parse with and without the optional H1 fields', () => {
    const base = { id: 'a', data: { label: 'a', type: 'function_definition' }, position: { x: 0, y: 0 } }
    expect(graphNodeSchema.safeParse(base).success).toBe(true)
    const rich = { ...base, data: { ...base.data, file: 'a.py', end_line: 9, metrics: { complexity: 1, tokens: 3, loc: 2 } } }
    expect(graphNodeSchema.parse(rich).data).toMatchObject({ file: 'a.py', end_line: 9, metrics: { complexity: 1 } })
  })

  it('rejects a source response without content', () => {
    expect(sourceResponseSchema.safeParse({ path: 'a.py' }).success).toBe(false)
  })
})

describe('response schemas reject drifted responses', () => {
  it('graph node without a label', () => {
    const bad = structuredClone(graph)
    // @ts-expect-error deliberately corrupting the shape
    delete bad.nodes[0].data.label
    expect(graphResponseSchema.safeParse(bad).success).toBe(false)
  })

  it('search with flat (non list-of-lists) ids', () => {
    expect(searchResponseSchema.safeParse({ ...search, ids: ['a', 'b'] }).success).toBe(false)
  })

  it('ask without an answer', () => {
    expect(askResponseSchema.safeParse({ sources: [] }).success).toBe(false)
  })

  it('ask source with an unknown hydration mode', () => {
    const bad = { answer: 'x', sources: [{ symbol: 's', file: 'f', lines: '1-2', hydrated: 'weird' }] }
    expect(askResponseSchema.safeParse(bad).success).toBe(false)
  })
})

// tree.json is written by hand to the documented H3 shape; replace it with a captured response after a re-index.
describe('tree schema', () => {
  it('accepts the nested fixture', () => {
    expect(treeNodeSchema.safeParse(treeFixture).success).toBe(true)
  })

  it('accepts a bare file, a folder without a rollup and a file with null metrics', () => {
    expect(treeNodeSchema.safeParse({ name: 'a.py', path: 'a.py', type: 'file' }).success).toBe(true)
    expect(treeNodeSchema.safeParse({ name: 'd', path: 'd', type: 'dir', children: [] }).success).toBe(true)
    expect(treeNodeSchema.safeParse({ name: 'a.py', path: 'a.py', type: 'file', node_id: 'x', metrics: null }).success).toBe(true)
  })

  it('rejects an unknown node type and a missing path', () => {
    expect(treeNodeSchema.safeParse({ name: 'a', path: 'a', type: 'link' }).success).toBe(false)
    expect(treeNodeSchema.safeParse({ name: 'a', type: 'file' }).success).toBe(false)
  })
})
