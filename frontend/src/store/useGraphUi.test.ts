import { beforeEach, describe, expect, it } from 'vitest'
import useGraphUi from './useGraphUi'

const ui = () => useGraphUi.getState()

describe('useGraphUi', () => {
  beforeEach(() => ui().reset())

  it('starts with external modules hidden and nothing selected', () => {
    expect([...ui().hiddenKinds]).toEqual(['external'])
    expect(ui().hiddenEdgeKinds.size).toBe(0)
    expect(ui().selectedId).toBeNull()
  })

  it('toggles node and edge kinds without mutating the previous sets (subscribers rely on identity)', () => {
    const before = ui().hiddenKinds
    ui().toggleKind('function')
    expect(ui().hiddenKinds).not.toBe(before)
    expect(before.has('function')).toBe(false)
    expect(ui().hiddenKinds.has('function')).toBe(true)
    ui().toggleKind('function')
    expect(ui().hiddenKinds.has('function')).toBe(false)

    ui().toggleEdgeKind('imports')
    expect(ui().hiddenEdgeKinds.has('imports')).toBe(true)
  })

  it('focus selects the node and issues a fresh request each time, even for the same node', () => {
    ui().focus('a')
    const first = ui().focusRequest
    ui().focus('a')
    expect(ui().selectedId).toBe('a')
    expect(ui().focusRequest).not.toBe(first)
    expect(ui().focusRequest!.nonce).toBe(first!.nonce + 1)
  })

  it('focus reveals a node whose kind is filtered out, but leaves visible kinds alone', () => {
    ui().focus('os', 'external')
    expect(ui().hiddenKinds.has('external')).toBe(false)

    const hidden = ui().hiddenKinds
    ui().focus('f', 'function')
    expect(ui().hiddenKinds).toBe(hidden)
  })

  it('select(null) deselects; reset restores defaults', () => {
    ui().focus('a', 'function')
    ui().toggleEdgeKind('calls')
    ui().select(null)
    expect(ui().selectedId).toBeNull()
    ui().reset()
    expect(ui().hiddenEdgeKinds.size).toBe(0)
    expect(ui().focusRequest).toBeNull()
  })

  it('highlight emphasises a group, clears the selection, un-hides needed kinds and requests a fit', () => {
    ui().select('x')
    ui().highlight(['a', 'b', 'c'], ['external', 'function'])
    expect(ui().selectedId).toBeNull()
    expect(ui().highlightedIds).toEqual(['a', 'b', 'c'])
    expect(ui().hiddenKinds.has('external')).toBe(false)
    const first = ui().fitRequest
    expect(first!.ids).toEqual(['a', 'b', 'c'])
    ui().highlight(['a', 'b', 'c'])
    expect(ui().fitRequest!.nonce).toBe(first!.nonce + 1)
  })

  it('selecting or focusing a node ends a highlight, and an empty highlight clears it', () => {
    ui().highlight(['a', 'b'])
    ui().select('a')
    expect(ui().highlightedIds).toBeNull()
    ui().highlight(['a', 'b'])
    ui().focus('b')
    expect(ui().highlightedIds).toBeNull()
    ui().highlight(['a'])
    ui().highlight([])
    expect(ui().highlightedIds).toBeNull()
    ui().highlight(['a'])
    ui().clearHighlight()
    expect(ui().highlightedIds).toBeNull()
  })

  it('relayout and resetView bump their nonces so the canvas can react', () => {
    const { relayoutNonce, resetViewNonce } = ui()
    ui().relayout()
    ui().resetView()
    expect(ui().relayoutNonce).toBe(relayoutNonce + 1)
    expect(ui().resetViewNonce).toBe(resetViewNonce + 1)
  })

  it('switching to the files view colours by package, maps the selection and drops symbol highlights', () => {
    ui().highlight(['f1', 'f2'], ['function'])
    ui().setViewMode('files', 'mod')
    expect(ui().viewMode).toBe('files')
    expect(ui().colorMode).toBe('package')
    expect(ui().selectedId).toBe('mod')
    expect(ui().highlightedIds).toBeNull()
    ui().setColorMode('kind')
    ui().setViewMode('symbols')
    expect(ui().viewMode).toBe('symbols')
    expect(ui().selectedId).toBe('mod')
    expect(ui().colorMode).toBe('kind')
  })

  it('focusing or highlighting functions or classes returns to the symbols view; modules stay in files', () => {
    ui().setViewMode('files')
    ui().focus('m', 'module')
    expect(ui().viewMode).toBe('files')
    ui().openFile('m')
    expect(ui().viewMode).toBe('files')
    ui().highlight(['m', 'n'], ['module'])
    expect(ui().viewMode).toBe('files')
    ui().focus('fn', 'function')
    expect(ui().viewMode).toBe('symbols')
    ui().setViewMode('files')
    ui().highlight(['a', 'b'], ['module', 'class'])
    expect(ui().viewMode).toBe('symbols')
  })

  it('cluster toggles and path filter are immutable updates and a new depth clears hidden clusters', () => {
    const before = ui().hiddenClusters
    ui().toggleCluster('pkg')
    expect(before.size).toBe(0)
    expect(ui().hiddenClusters.has('pkg')).toBe(true)
    ui().setPathFilter('api/')
    expect(ui().pathFilter).toBe('api/')
    const hidden = ui().hiddenClusters
    ui().setClusterDepth(ui().clusterDepth)
    expect(ui().hiddenClusters).toBe(hidden)
    ui().setClusterDepth(1)
    expect(ui().hiddenClusters.size).toBe(0)
    ui().reset()
    expect(ui().viewMode).toBe('symbols')
    expect(ui().pathFilter).toBe('')
  })

  it('returning to kind colours clears the package filters, whose controls it hides', () => {
    ui().setColorMode('package')
    ui().toggleCluster('pkg')
    ui().setPathFilter('api/')
    ui().setColorMode('kind')
    expect(ui().hiddenClusters.size).toBe(0)
    expect(ui().pathFilter).toBe('')
  })
})
