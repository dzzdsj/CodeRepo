import { describe, expect, it } from 'vitest'

import { renderMarkdown } from './markdown'

describe('renderMarkdown', () => {
  it('把 [n] 渲染成可点击引用按钮', () => {
    const html = renderMarkdown('根据 [1] 与 [2] 的说明')
    expect(html).toContain('data-citation-ref="1"')
    expect(html).toContain('data-citation-ref="2"')
    expect(html).toContain('>[1]</button>')
  })

  it('渲染代码块并高亮关键字', () => {
    const html = renderMarkdown('```js\nconst a = 1\n```')
    expect(html).toContain('<pre class="hljs">')
    expect(html).toContain('class="language-js"')
    expect(html).toContain('hljs-keyword')
  })

  it('代码块内的 [n] 不生成引用按钮', () => {
    const html = renderMarkdown('```\nA[1]\n```')
    expect(html).not.toContain('data-citation-ref')
    expect(html).toContain('A[1]')
  })

  it('转义 HTML 防止注入', () => {
    const html = renderMarkdown('<img src=x onerror=alert(1)>')
    expect(html).not.toContain('<img')
    expect(html).toContain('&lt;img')
  })

  it('渲染标题、列表与表格', () => {
    const html = renderMarkdown('# 标题\n\n- 一\n- 二\n\n| A | B |\n| - | - |\n| 1 | 2 |')
    expect(html).toContain('<h1>标题</h1>')
    expect(html).toContain('<li>一</li>')
    expect(html).toContain('<table>')
  })
})
