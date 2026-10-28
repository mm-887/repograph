import type { ReactElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it } from 'vitest'
import { ApiError } from '../../api/errors'
import type { NodeDetail, SourceResponse } from '../../api/schemas'
import { lineWindow, sourceErrorMessage } from '../../graph/codeView'
import { CodeBody, CodeLines } from './CodePanel'
import nodeFixture from '../../api/__fixtures__/node.json'
import nodeModuleFixture from '../../api/__fixtures__/node_module.json'
import sourceFixture from '../../api/__fixtures__/source.json'

const fn = { kind: 'function', file: 'pkg/api.py', line: 5, endLine: 8, metrics: null } as const
const mod = { kind: 'module', file: 'pkg/api.py', line: null, endLine: null, metrics: null } as const
const ok = { isPending: false, error: null, data: sourceFixture as SourceResponse }
const noop = () => {}
const html = (el: ReactElement) => renderToStaticMarkup(el)

describe('CodeLines', () => {
  it('shows the file content line by line and marks exactly the node lines', () => {
    const out = html(<CodeLines source={sourceFixture} start={5} end={8} />)
    const highlighted = [...out.matchAll(/data-line="(\d+)" data-highlighted="true"/g)].map((m) => Number(m[1]))
    expect(highlighted).toEqual([5, 6, 7, 8])
    expect(out).toContain('def run(x):')
    expect(out).toContain('return util.go(x)')
    expect(out).not.toContain('role="note"')
  })

  it('marks nothing for a module and shows every line', () => {
    const out = html(<CodeLines source={sourceFixture} start={null} end={null} />)
    expect(out).not.toContain('data-highlighted')
    expect(out.match(/data-line="/g)).toHaveLength(8)
  })

  it('warns when the file was truncated', () => {
    const out = html(<CodeLines source={{ ...sourceFixture, truncated: true }} start={null} end={null} />)
    expect(out).toContain('role="note"')
    expect(out).toContain('only the beginning is shown')
  })

  it('keeps leading indentation and splits CRLF files without stray carriage returns', () => {
    const out = html(<CodeLines source={{ path: 'a.py', content: 'def f():\r\n    if x:\r\n        return 1\r\n' }} start={null} end={null} />)
    expect(out).toContain('>    if x:</span>')
    expect(out).toContain('>        return 1</span>')
    expect(out).not.toContain('\r')
    expect(out.match(/data-line="/g)).toHaveLength(3)
    expect(out).toContain('white-space:pre')
  })

  it('escapes code instead of rendering it as markup', () => {
    const out = html(<CodeLines source={{ path: 'a.py', content: '<img src=x onerror=alert(1)>\n' }} start={null} end={null} />)
    expect(out).not.toContain('<img')
    expect(out).toContain('&lt;img')
  })
})

describe('lineWindow', () => {
  it('shows small files whole and windows large ones around the node', () => {
    expect(lineWindow(100, 50, 60, false)).toEqual([1, 100])
    expect(lineWindow(10000, 5000, 5010, false)).toEqual([4600, 5410])
    expect(lineWindow(10000, 5, 9, false)).toEqual([1, 409])
    expect(lineWindow(10000, 5000, 5010, true)).toEqual([1, 10000])
  })
})

describe('CodeBody states', () => {
  it('renders code, metrics and highlighted lines for a symbol', () => {
    const out = html(<CodeBody attrs={fn} source={ok} detail={{ data: nodeFixture as NodeDetail }} onOpen={noop} />)
    expect(out).toContain('data-testid="metrics"')
    expect(out).toContain('Complexity')
    expect(out).toContain('>22<')
    expect(out).toContain('data-highlighted="true"')
    expect(out).not.toContain('Total complexity')
  })

  it('shows file totals, import count and imported names for a module', () => {
    const out = html(<CodeBody attrs={mod} source={ok} detail={{ data: nodeModuleFixture as NodeDetail }} onOpen={noop} />)
    expect(out).toContain('Total complexity')
    expect(out).toContain('Max complexity')
    expect(out).toContain('Imports')
    expect(out).toContain('pkg/util.py')
    expect(out).toContain('util')
    expect(out).not.toContain('data-highlighted')
  })

  it('says to re-index when the graph has no metrics instead of showing zeros', () => {
    const out = html(<CodeBody attrs={fn} source={ok} detail={{ data: undefined }} onOpen={noop} />)
    expect(out).toContain('data-testid="no-metrics"')
    expect(out).toContain('Re-index')
    expect(out).toContain('def run(x):')
  })

  it('shows a loading state', () => {
    const out = html(<CodeBody attrs={fn} source={{ isPending: true, error: null, data: undefined }} detail={{ data: undefined }} onOpen={noop} />)
    expect(out).toContain('Loading code')
  })

  it.each([
    [new ApiError('client', 'Binary file', 415), 'binary'],
    [new ApiError('not_found', 'File not found', 404), 'not in the local checkout'],
    [new ApiError('network', 'Could not connect to the server.'), 'Could not connect'],
  ])('shows a readable error (%#)', (error, text) => {
    const out = html(<CodeBody attrs={fn} source={{ isPending: false, error, data: undefined }} detail={{ data: undefined }} onOpen={noop} />)
    expect(out).toContain('role="alert"')
    expect(out).toContain(text)
  })

  it('does not request code for an external module', () => {
    const out = html(<CodeBody attrs={{ ...mod, kind: 'external', file: '' }} source={{ isPending: true, error: null, data: undefined }} detail={{ data: undefined }} onOpen={noop} />)
    expect(out).toContain('external module')
    expect(out).not.toContain('Loading code')
  })
})

describe('sourceErrorMessage', () => {
  it('maps 415 and 404 and passes other messages through', () => {
    expect(sourceErrorMessage(new ApiError('client', 'x', 415))).toMatch(/binary/)
    expect(sourceErrorMessage(new ApiError('client', 'Unsafe path', 400))).toBe('Unsafe path')
    expect(sourceErrorMessage('odd')).toBe('Something went wrong')
  })
})
