# M4-09 验收与压测报告

## 1. 环境与方法

- 后端：FastAPI + uvicorn 单 worker，SQLite（临时库）、内存向量库、mock 模型（chat/embedding/rerank），调度器关闭
- 数据：空知识库（问答走检索兜底链路），管理员账号由环境变量初始化
- 脚本：[backend/evaluation/load_test.py](backend/evaluation/load_test.py)，覆盖 UAT 冒烟与 SSE 并发压测
- 复跑命令：

```bash
cd backend
APP__DATABASE_URL=sqlite:///./.loadtest.db APP__VECTOR_STORE__BACKEND=memory \
APP__SCHEDULER__ENABLED=false APP__INITIAL_ADMIN_USERNAME=admin \
APP__INITIAL_ADMIN_PASSWORD=admin12345 \
.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8899
# 另开终端
.venv/bin/python -m evaluation.load_test --base-url http://127.0.0.1:8899 \
  --username admin --password admin12345 --concurrency 20 --duration 30
```

## 2. UAT 冒烟结果

| 用例 | 结果 | 说明 |
| --- | --- | --- |
| 健康检查 | PASS | HTTP 200 |
| 指标输出 `/api/v1/metrics` | PASS | Prometheus text 可抓取 |
| 统计概览 `/api/v1/stats/overview` | PASS | 管理员鉴权通过 |
| 未命中池 `/api/v1/feedback/unanswerable` | PASS | 管理员鉴权通过 |
| 知识源列表 `/api/v1/knowledge/sources` | PASS | HTTP 200 |
| SSE 流式问答 | PASS | 首字 0.009s，完整 0.009s（mock 模型） |

## 3. 压测结果

| 并发 | QPS | 请求数 | 失败 | 错误率 | 首字 P50/P95 (s) | 端到端 P50/P95 (s) |
| --- | --- | --- | --- | --- | --- | --- |
| 10 | 123.33 | 5556 | 0 | 0.0 | 0.0345 / 0.0473 | 0.0381 / 0.0509 |
| 20 | 119.91 | 3609 | 0 | 0.0 | 0.0703 / 0.0926 | 0.0777 / 0.1009 |

对照 NFR-01：首字 P95 ≤3s、完整 P95 ≤15s，本地 mock 环境下均远低于阈值；QPS 在 20 并发下保持约 120，无错误。

## 4. 结论与限制

- 本轮验收通过范围：核心接口 UAT 冒烟、SSE 问答链路、并发稳定性（20 并发无失败）。
- 结果不代表真实模型时延：mock chat 无生成耗时，真实环境首字/完整延迟主要由模型网关决定，需在测试环境用真实 Provider + MySQL + Chroma 复跑。
- 引用准确率 ≥90% 未验证：mock 模型不产生 `[n]` 引用，评测报告中该指标为「跳过」；需接入真实 chat 模型后执行 `python -m evaluation --min-citation-precision 0.9`。
- 前置项状态更新：M0-03（MySQL DDL）、M0-04（trace id / 限流）、M0-06（部署物料）、M0-07（Chroma 服务封装）现已全部完成，可在测试环境用真实 Provider + MySQL + Chroma 复跑本报告中的压测与引用准确率验证。
- 失败项修复：本轮未发现功能失败；已知风险为真实模型延迟与 MySQL ngram 召回效果，纳入 M4-08/M4-09 的真实环境复验。
