# 切片策略

## 切分参数
切片大小 chunk_size 默认 1000 字符，重叠 chunk_overlap 默认 200 字符，均可在 config.yaml 的 parser 节点调整。

## 段落聚合
普通文本按段落聚合，超过 chunk_size 的段落使用滑动窗口切分，保证每个切片长度不超过上限。

## 元数据
每个切片写入 source_id、document_id、doc_type、system、file_name、chunk_index 等元数据，便于检索过滤与来源展示。
