# 向量索引

## 双写流程
解析完成后执行索引：批量调用 embedding 接口生成向量，MySQL 写入 chunks 表，同时向 Chroma 执行 upsert，保证两边数据一致。

## 失败标记
Chroma 写入失败时把 document.status 标记为 index_failed，并返回 50002，等待对账补偿任务重试。

## 幂等
索引前按 document_id 删除旧向量，重复索引不会产生重复向量。

## 对账补偿
每日任务扫描 index_failed 文档与 Chroma 孤儿向量，自动重试或清理，保证向量与元数据最终一致。
