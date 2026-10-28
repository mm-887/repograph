import type { ReactElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { beforeEach, describe, expect, it } from 'vitest'
import type { TreeNode } from '../../api/schemas'
import treeFixture from '../../api/__fixtures__/tree.json'
import { collectFileIds, complexityTone, countFiles, fileComplexity } from '../../graph/fileTree'
import useGraphUi from '../../store/useGraphUi'
import { ComplexityBadge, TreeList } from './FileTree'

const tree = treeFixture as TreeNode
const API = '/srv/repositories/o/r/pkg/api.py:/srv/repositories/o/r/pkg/api.py:0'
const UTIL = '/srv/repositories/o/r/pkg/util.py:/srv/repositories/o/r/pkg/util.py:0'
const MAIN = '/srv/repositories/o/r/main.py:/srv/repositories/o/r/main.py:0'
const html = (el: ReactElement) => renderToStaticMarkup(el)
const noop = () => {}

const list = (expanded: string[], selectedId: string | null = null, inGraph: (id: string) => boolean = () => true) =>
  html(
    <TreeList
      tree={tree}
      expanded={new Set(expanded)}
      selectedId={selectedId}
      inGraph={inGraph}
      onToggle={noop}
      onFile={noop}
      onFolder={noop}
    />,
  )

describe('file tree helpers', () => {
  it('collects the node ids of every file under a folder, skipping ids missing from the graph', () => {
    expect(collectFileIds(tree)).toEqual([API, UTIL, MAIN])
    expect(collectFileIds(tree.children![0])).toEqual([API, UTIL])
    expect(collectFileIds(tree, (id) => id !== UTIL)).toEqual([API, MAIN])
  })

  it('counts files from the rollup, or by walking when there is none', () => {
    expect(countFiles(tree.children![0])).toBe(2)
    expect(countFiles({ name: 'd', path: 'd', type: 'dir', children: [tree.children![1], tree.children![1]] })).toBe(2)
    expect(countFiles(tree.children![1])).toBe(1)
  })

  it('uses the highest complexity of a file and null when the graph has no metrics', () => {
    expect(fileComplexity(tree.children![0].children![0])).toBe(6)
    expect(fileComplexity(tree.children![1])).toBeNull()
  })

  it('maps complexity to tones', () => {
    expect([1, 9, 10, 19, 20, 50].map(complexityTone)).toEqual(['low', 'low', 'medium', 'medium', 'high', 'high'])
  })
})

describe('TreeList', () => {
  it('shows only top level entries while folders are collapsed, folders first', () => {
    const out = list([])
    expect(out).toContain('pkg')
    expect(out).toContain('main.py')
    expect(out).not.toContain('api.py')
    expect(out.indexOf('pkg')).toBeLessThan(out.indexOf('main.py'))
    expect(out).toContain('aria-label="Expand pkg"')
  })

  it('shows the children of an expanded folder with complexity badges', () => {
    const out = list(['pkg'])
    expect(out).toContain('aria-label="Collapse pkg"')
    expect(out).toContain('api.py')
    expect(out).toContain('util.py')
    expect(out.match(/data-testid="complexity-badge"/g)).toHaveLength(2)
  })

  it('marks the selected file and disables files that are not in the graph', () => {
    expect(list(['pkg'], API)).toContain('aria-current="true"')
    expect(list(['pkg'])).not.toContain('aria-current')
    const out = list(['pkg'], null, (id) => id !== UTIL)
    expect(out.match(/disabled=""/g)).toHaveLength(1)
  })

  it('renders a file without metrics and an empty repository', () => {
    expect(list([])).toContain('main.py')
    expect(html(<TreeList tree={{ ...tree, children: [] }} expanded={new Set()} selectedId={null} inGraph={() => true} onToggle={noop} onFile={noop} onFolder={noop} />)).toContain('No indexed files were found.')
  })
})

describe('ComplexityBadge', () => {
  it('renders nothing without a value', () => {
    expect(html(<ComplexityBadge value={null} />)).toBe('')
    expect(html(<ComplexityBadge value={12} />)).toContain('>12<')
  })
})

describe('opening a file from the tree', () => {
  beforeEach(() => useGraphUi.getState().reset())

  it('selects the module, requests the camera and switches the Inspector to the Code tab', () => {
    useGraphUi.getState().openFile('m')
    const s = useGraphUi.getState()
    expect(s.selectedId).toBe('m')
    expect(s.inspectorTab).toBe('code')
    expect(s.focusRequest?.id).toBe('m')
  })

  it('reveals the module kind when it was filtered out, and resets the tab on other selections', () => {
    useGraphUi.getState().toggleKind('module')
    useGraphUi.getState().openFile('m')
    expect(useGraphUi.getState().hiddenKinds.has('module')).toBe(false)
    useGraphUi.getState().focus('f', 'function')
    expect(useGraphUi.getState().inspectorTab).toBe('relations')
    useGraphUi.getState().openFile('m')
    useGraphUi.getState().select('g')
    expect(useGraphUi.getState().inspectorTab).toBe('relations')
  })

  it('a folder highlight shows the group with its note and leaves the code tab', () => {
    useGraphUi.getState().openFile('m')
    useGraphUi.getState().highlight(['a', 'b'], ['module'], 'Files in pkg/')
    const s = useGraphUi.getState()
    expect(s.highlightedIds).toEqual(['a', 'b'])
    expect(s.highlightNote).toBe('Files in pkg/')
    expect(s.selectedId).toBeNull()
    expect(s.inspectorTab).toBe('relations')
  })
})
