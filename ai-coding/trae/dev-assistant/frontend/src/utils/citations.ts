export type CitationSegment =
  | { type: 'text'; text: string }
  | { type: 'cite'; refNo: number }

const CITATION_RE = /\[(\d+)\]/g

/** 把答案文本拆成普通文本与 [n] 引用片段，供模板安全渲染（不使用 v-html）。 */
export function parseCitationSegments(content: string): CitationSegment[] {
  const segments: CitationSegment[] = []
  let lastIndex = 0
  for (const match of content.matchAll(CITATION_RE)) {
    const index = match.index ?? 0
    if (index > lastIndex) {
      segments.push({ type: 'text', text: content.slice(lastIndex, index) })
    }
    segments.push({ type: 'cite', refNo: Number(match[1]) })
    lastIndex = index + match[0].length
  }
  if (lastIndex < content.length) {
    segments.push({ type: 'text', text: content.slice(lastIndex) })
  }
  return segments
}
