# 增量同步

## content_hash
同步时先计算文件内容 hash，与 documents.content_hash 比对，未变更的文件直接跳过，不重复入库。

## 变更处理
hash 变化时重新解析、重新切片并重建向量；单文件失败只记录失败日志，不影响整批任务。

## 日志
每次同步写入 sync_logs，记录新增、跳过、失败数量与耗时，可在知识库页面查看。

## 调度
APScheduler 每日 02:00 执行同步任务；也可通过 POST /api/v1/knowledge/sources/{id}/sync 手动触发。
