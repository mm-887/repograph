import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it } from 'vitest'
import MarkdownAnswer from './MarkdownAnswer'
import ask from '../../api/__fixtures__/ask.json'

const html = (md: string) => renderToStaticMarkup(<MarkdownAnswer>{md}</MarkdownAnswer>)

describe('MarkdownAnswer', () => {
  it('renders the structure of a real answer: headings, bold, bullet lists and inline code', () => {
    const out = html(ask.answer)
    expect(out).toMatch(/<h4[^>]*>Direct Callers<\/h4>/)
    expect(out).toContain('<ul')
    expect(out).toMatch(/<strong[^>]*><code[^>]*>Session\.request<\/code><\/strong>/)
    expect(out).not.toContain('###') // markdown syntax must not leak through
  })

  it('renders fenced code as a block, inline code as inline', () => {
    const out = html('Use `x` here:\n\n```python\nprint(1)\n```\n')
    expect(out).toMatch(/<p[^>]*>Use <code[^>]*text-teal-300[^>]*>x<\/code> here:<\/p>/)
    expect(out).toMatch(/<pre[^>]*><code[^>]*language-python[^>]*>print\(1\)\n<\/code><\/pre>/)
  })

  it('renders GitHub-flavoured tables inside a scroll container', () => {
    const out = html('| a | b |\n|---|---|\n| 1 | 2 |\n')
    expect(out).toMatch(/<div class="overflow-x-auto[^"]*"><table/)
    expect(out).toContain('<th')
  })

  it('shows raw HTML from the model as inert text', () => {
    const out = html('<img src=x onerror="alert(1)"> and <script>alert(2)</script>')
    expect(out).not.toMatch(/<img|<script/)
    expect(out).toContain('&lt;img')
  })

  it('drops javascript: links and opens real links safely', () => {
    expect(html('[click](javascript:alert(1))')).not.toMatch(/javascript:/i)
    const out = html('[docs](https://example.com/x)')
    expect(out).toContain('href="https://example.com/x"')
    expect(out).toContain('rel="noreferrer noopener"')
    expect(out).toContain('target="_blank"')
  })
})
