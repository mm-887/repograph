import { describe, expect, it } from 'vitest'
import {
  askResponseSchema,
  debugResponseSchema,
  graphResponseSchema,
  healthSchema,
  searchResponseSchema,
  symbolResponseSchema,
} from './schemas'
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
