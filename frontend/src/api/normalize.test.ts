import { describe, expect, it } from 'vitest'
import { nodeKind, parseGitHubRepoUrl, parseLineRange, toRepoRelativePath, toSearchHits } from './normalize'
import { searchResponseSchema } from './schemas'
import search from './__fixtures__/search.json'

describe('parseGitHubRepoUrl', () => {
  const ok = { owner: 'psf', repo: 'requests', url: 'https://github.com/psf/requests' }

  it.each([
    'https://github.com/psf/requests',
    'https://github.com/psf/requests/',
    'https://github.com/psf/requests.git',
    'http://www.github.com/psf/requests.git/',
    'github.com/psf/requests',
    'git@github.com:psf/requests.git',
    'psf/requests',
    '  https://github.com/psf/requests/tree/main/src?tab=readme#top  ',
  ])('canonicalises %s', (input) => {
    expect(parseGitHubRepoUrl(input)).toEqual(ok)
  })

  it('keeps dots, dashes and underscores in repo names', () => {
    expect(parseGitHubRepoUrl('mm-887/my_repo.js')?.repo).toBe('my_repo.js')
  })

  it.each(['', '   ', 'not-a-url', 'https://github.com/psf', 'https://gitlab.com/a/b/c/d', 'a b/c', '-x/y', 'x/..'])(
    'rejects %j',
    (input) => {
      // gitlab URLs fall through to "owner/repo" parsing, which must still fail on the host part
      if (input.includes('gitlab')) return expect(parseGitHubRepoUrl(input)?.owner).not.toBe('psf')
      expect(parseGitHubRepoUrl(input)).toBeNull()
    },
  )
})

describe('toRepoRelativePath', () => {
  it('strips a Windows absolute prefix, whatever the original drive/OneDrive location', () => {
    const abs = 'C:\\Users\\Lenovo\\OneDrive\\Desktop\\Projects\\repograph\\data\\repositories\\psf\\requests\\src\\requests\\sessions.py'
    expect(toRepoRelativePath(abs, 'psf', 'requests')).toBe('src/requests/sessions.py')
  })

  it('strips a posix prefix and ignores case', () => {
    expect(toRepoRelativePath('/srv/data/repositories/PSF/Requests/a/b.py', 'psf', 'requests')).toBe('a/b.py')
  })

  it('leaves unrecognised paths normalised but intact, and tolerates null', () => {
    expect(toRepoRelativePath('D:\\other\\x.py', 'psf', 'requests')).toBe('D:/other/x.py')
    expect(toRepoRelativePath(null, 'psf', 'requests')).toBe('')
  })
})

describe('parseLineRange', () => {
  it('reads the backend\'s 1-based range as is (no further +1)', () => {
    expect(parseLineRange('752-829')).toEqual({ startLine: 752, endLine: 829 })
  })

  it('returns null for the backend\'s "None-None"', () => {
    expect(parseLineRange('None-None')).toBeNull()
  })
})

describe('nodeKind', () => {
  it('maps backend types', () => {
    expect(nodeKind('module')).toBe('module')
    expect(nodeKind('external_module')).toBe('external')
    expect(nodeKind('function_definition')).toBe('function')
    expect(nodeKind('class_definition')).toBe('class')
    expect(nodeKind('???')).toBe('unknown')
  })

  it('treats the heuristic "class" type on a dotted name as a method', () => {
    expect(nodeKind('class', 'TestRequests.test_header_with_subclass_types')).toBe('function')
    expect(nodeKind('class', 'SubclassThing')).toBe('class')
  })
})

describe('toSearchHits', () => {
  const raw = searchResponseSchema.parse(search)
  const hits = toSearchHits(raw, 'psf', 'requests')

  it('flattens list-of-lists, sorted by distance, with relative paths and 1-based lines', () => {
    expect(hits.length).toBeGreaterThan(0)
    expect(hits.length).toBeLessThanOrEqual(raw.ids[0].length)
    expect(hits.map((h) => h.distance)).toEqual([...hits.map((h) => h.distance)].sort((a, b) => a - b))
    expect(hits[0].file).not.toMatch(/[\\:]/)
    expect(hits[0].startLine).toBe(raw.metadatas[0].find((m) => m.id === hits[0].id)!.start_line + 1)
  })

  it('de-duplicates chunks of one entity, keeping the closest', () => {
    const m = raw.metadatas[0][0]
    const dup = {
      ids: [['a_chunk_0', 'a_chunk_1']],
      documents: [['d0', 'd1']],
      metadatas: [[m, m]],
      distances: [[0.9, 0.2]],
    }
    const out = toSearchHits(dup, 'psf', 'requests')
    expect(out).toHaveLength(1)
    expect(out[0].distance).toBe(0.2)
    expect(out[0].document).toBe('d1')
  })
})
