import { describe, expect, it } from 'vitest'

import { parseCitationSegments } from './citations'

describe('parseCitationSegments', () => {
  it('纯文本返回单个文本片段', () => {
    expect(parseCitationSegments('没有引用的答案')).toEqual([
      { type: 'text', text: '没有引用的答案' },
    ])
  })

  it('拆出引用编号并保留前后文本', () => {
    expect(parseCitationSegments('根据 [1] 和 [2] 的内容')).toEqual([
      { type: 'text', text: '根据 ' },
      { type: 'cite', refNo: 1 },
      { type: 'text', text: ' 和 ' },
      { type: 'cite', refNo: 2 },
      { type: 'text', text: ' 的内容' },
    ])
  })

  it('处理开头与结尾的引用', () => {
    expect(parseCitationSegments('[3]结论[4]')).toEqual([
      { type: 'cite', refNo: 3 },
      { type: 'text', text: '结论' },
      { type: 'cite', refNo: 4 },
    ])
  })

  it('保留重复引用以便按出现位置渲染', () => {
    expect(parseCitationSegments('[1][1]')).toEqual([
      { type: 'cite', refNo: 1 },
      { type: 'cite', refNo: 1 },
    ])
  })

  it('空文本返回空数组', () => {
    expect(parseCitationSegments('')).toEqual([])
  })
})
