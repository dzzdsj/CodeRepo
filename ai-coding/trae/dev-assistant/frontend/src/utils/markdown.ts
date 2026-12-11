import hljs from 'highlight.js/lib/common'
import MarkdownIt from 'markdown-it'

const CITATION_RE = /\[(\d+)\]/g

function escapeHtml(value: string): string {
  return value
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
}

function highlightCode(code: string, lang: string): string {
  const language = lang && hljs.getLanguage(lang) ? lang : ''
  if (!language) {
    return `<pre class="hljs"><code>${escapeHtml(code)}</code></pre>`
  }
  const highlighted = hljs.highlight(code, { language, ignoreIllegals: true }).value
  return `<pre class="hljs"><code class="language-${language}">${highlighted}</code></pre>`
}

const md = new MarkdownIt({
  // 禁止原始 HTML，避免答案内容注入脚本
  html: false,
  linkify: true,
  breaks: true,
  highlight: highlightCode,
})

// 把正文中的 [n] 渲染为可点击按钮，点击由容器统一事件委托处理
md.renderer.rules.text = (tokens, idx) => {
  const content = tokens[idx].content
  let html = ''
  let lastIndex = 0
  for (const match of content.matchAll(CITATION_RE)) {
    const index = match.index ?? 0
    const refNo = match[1]
    html += escapeHtml(content.slice(lastIndex, index))
    html += `<button type="button" class="citation-ref" data-citation-ref="${refNo}">[${refNo}]</button>`
    lastIndex = index + match[0].length
  }
  return html + escapeHtml(content.slice(lastIndex))
}

/** 渲染答案 Markdown：代码高亮 + 引用角标，返回可直接插入的 HTML。 */
export function renderMarkdown(content: string): string {
  return md.render(content)
}
