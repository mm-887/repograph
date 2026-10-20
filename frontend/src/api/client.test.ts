import { afterEach, describe, expect, it, vi } from 'vitest'
import { apiRequest } from './client'
import { askQuestion, cloneRepo, getGraph, getRepoStatus, searchSymbols } from './endpoints'
import { ApiError } from './errors'
import { healthSchema } from './schemas'
import ask from './__fixtures__/ask.json'
import askNoContext from './__fixtures__/ask_no_context.json'
import clone422 from './__fixtures__/clone_422.json'
import debugMissing from './__fixtures__/debug_missing.json'
import graph from './__fixtures__/graph.json'
import search from './__fixtures__/search.json'

const respond = (status: number, body: unknown) =>
  vi.fn().mockResolvedValue(
    new Response(typeof body === 'string' ? body : JSON.stringify(body), { status }),
  )

const stubFetch = (fn: ReturnType<typeof vi.fn>) => vi.stubGlobal('fetch', fn)

afterEach(() => vi.unstubAllGlobals())

const failure = async (p: Promise<unknown>) => {
  try {
    await p
  } catch (e) {
    return e as ApiError
  }
  throw new Error('expected the promise to reject')
}

describe('apiRequest error handling', () => {
  it('maps a 404 {detail} to not_found with the backend message', async () => {
    stubFetch(respond(404, { detail: 'Repo not found. Please clone it first.' }))
    const e = await failure(apiRequest('/x', healthSchema))
    expect(e).toBeInstanceOf(ApiError)
    expect([e.kind, e.status, e.message]).toEqual(['not_found', 404, 'Repo not found. Please clone it first.'])
  })

  it('flattens a 422 detail list into one line', async () => {
    stubFetch(respond(422, clone422))
    const e = await failure(apiRequest('/x', healthSchema))
    expect([e.kind, e.message]).toEqual(['validation', 'repo_url: Field required'])
  })

  it('treats a bare-text 500 as a server error', async () => {
    stubFetch(respond(500, 'Internal Server Error'))
    const e = await failure(apiRequest('/x', healthSchema))
    expect([e.kind, e.status]).toEqual(['server', 500])
    expect(e.message).toMatch(/internal error/i)
  })

  it('keeps the {detail} of a handled 500 (clone failures)', async () => {
    stubFetch(respond(500, { detail: 'list index out of range' }))
    expect((await failure(apiRequest('/x', healthSchema))).message).toBe('list index out of range')
  })

  it('reports the dev proxy 502 as an unreachable backend', async () => {
    stubFetch(respond(502, ''))
    const e = await failure(apiRequest('/x', healthSchema))
    expect(e.kind).toBe('unreachable')
    expect(e.message).toMatch(/backend/i)
  })

  it('reports a failed fetch as a network error', async () => {
    stubFetch(vi.fn().mockRejectedValue(new TypeError('Failed to fetch')))
    expect((await failure(apiRequest('/x', healthSchema))).kind).toBe('network')
  })

  it('rethrows aborts untouched', async () => {
    const abort = new DOMException('aborted', 'AbortError')
    stubFetch(vi.fn().mockRejectedValue(abort))
    await expect(apiRequest('/x', healthSchema)).rejects.toBe(abort)
  })

  it('flags a 200 with the wrong shape as a schema error', async () => {
    stubFetch(respond(200, { nope: true }))
    const e = await failure(apiRequest('/x', healthSchema))
    expect(e.kind).toBe('schema')
    expect(e.message).toMatch(/Unexpected response/)
  })

  it('sends JSON bodies and query params', async () => {
    const fetchMock = respond(200, { message: 'm', status: 's', app: 'a' })
    stubFetch(fetchMock)
    await apiRequest('/p', healthSchema, { method: 'POST', body: { a: 1 }, params: { q: 'a b', skip: undefined } })
    const [url, init] = fetchMock.mock.calls[0]
    expect(url).toBe('/api/p?q=a+b')
    expect(init.method).toBe('POST')
    expect(init.body).toBe('{"a":1}')
    expect(init.headers).toEqual({ 'Content-Type': 'application/json' })
  })
})

describe('endpoints', () => {
  it('cloneRepo rejects a bad URL without touching the network', async () => {
    const fetchMock = vi.fn()
    stubFetch(fetchMock)
    const e = await failure(cloneRepo('not-a-url'))
    expect(e.kind).toBe('validation')
    expect(fetchMock).not.toHaveBeenCalled()
  })

  it('cloneRepo sends the canonical URL', async () => {
    const fetchMock = respond(200, {
      message: 'ok',
      full_path: '/p',
      owner: 'psf',
      repo_name: 'requests',
      graph: { nodes: 1, edges: 2 },
    })
    stubFetch(fetchMock)
    await cloneRepo('psf/requests.git')
    expect(JSON.parse(fetchMock.mock.calls[0][1].body)).toEqual({ repo_url: 'https://github.com/psf/requests' })
  })

  it('getRepoStatus turns the 200 {error} into a backend ApiError', async () => {
    stubFetch(respond(200, debugMissing))
    const e = await failure(getRepoStatus('a', 'b'))
    expect([e.kind, e.message]).toEqual(['backend', 'Graph not loaded. Re-index first.'])
  })

  it('searchSymbols treats the backend 404 as an empty result', async () => {
    stubFetch(respond(404, { detail: 'No results found' }))
    expect(await searchSymbols('a', 'b', 'q')).toEqual([])
  })

  it('searchSymbols still throws other errors', async () => {
    stubFetch(respond(500, 'Internal Server Error'))
    expect((await failure(searchSymbols('a', 'b', 'q'))).kind).toBe('server')
  })

  it('searchSymbols normalises a real response', async () => {
    stubFetch(respond(200, search))
    const hits = await searchSymbols('psf', 'requests', 'session retries')
    expect(hits[0].file).not.toMatch(/\\|^[A-Za-z]:/)
  })

  it('askQuestion normalises the full response', async () => {
    stubFetch(respond(200, ask))
    const r = await askQuestion('psf', 'requests', 'Who calls Session.send?')
    expect(r.noContext).toBe(false)
    expect(r.direction).toBe('in')
    expect(r.seedSymbol).toBe('Session.send')
    expect(r.sources[0]).toMatchObject({ symbol: 'Session.send', file: 'src/requests/sessions.py', startLine: 752, hydrated: 'full_code' })
  })

  it('askQuestion explains a bare 500 (the backend does not catch LLM failures) but keeps real error details', async () => {
    stubFetch(respond(500, 'Internal Server Error'))
    const e = await failure(askQuestion('a', 'b', 'q'))
    expect([e.kind, e.status]).toEqual(['server', 500])
    expect(e.message).toMatch(/language model.*(rate-limited|unavailable)/i)
    stubFetch(respond(500, { detail: 'something specific' }))
    expect((await failure(askQuestion('a', 'b', 'q'))).message).toBe('something specific')
  })

  it('askQuestion handles the answer-only "No context found" shape', async () => {
    stubFetch(respond(200, askNoContext))
    expect(await askQuestion('a', 'b', 'q')).toEqual({
      answer: 'No context found',
      seedSymbol: null,
      direction: null,
      traversedPath: [],
      sources: [],
      noContext: true,
    })
  })

  it('getGraph asks the server to skip its expensive spring layout', async () => {
    const fetchMock = respond(200, graph)
    stubFetch(fetchMock)
    const g = await getGraph('psf', 'requests')
    expect(fetchMock.mock.calls[0][0]).toBe('/api/repos/psf/requests/graph?layout=false')
    expect(g.nodes.length).toBe(graph.nodes.length)
  })

  it('url-encodes owner and repo segments', async () => {
    const fetchMock = respond(404, { detail: 'x' })
    stubFetch(fetchMock)
    await searchSymbols('o w', 'r/x', 'q')
    expect(fetchMock.mock.calls[0][0]).toBe('/api/repos/o%20w/r%2Fx/search?query=q')
  })
})
