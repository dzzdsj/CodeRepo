# AI 研发助手 概要设计方案

| 项目 | 内容 |
| --- | --- |
| 文档版本 | v0.2 |
| 状态 | 待评审 |
| 上游文档 | proposal.md（需求提案） |
| 技术栈 | Python + FastAPI / Vue 3 + TypeScript / MySQL 8 + Chroma 单节点服务 |

> 本文档为概要设计，目标是明确系统分层、模块职责、核心流程、数据模型与接口边界，作为详细设计与开发的输入。具体类/方法级实现不在本文档范围内。

## 1. 设计目标与原则

### 1.1 设计目标

- 对齐 proposal.md 的 P0 功能：问答+引用、多轮会话、联调检索/示例/试调用、知识库摄入与同步、账号与反馈闭环。
- 保证可插拔：模型提供方、向量存储、切分策略、知识源采集器均能通过配置替换。
- 保证安全可控：试调用白名单、凭证加密、脱敏与审计全链路覆盖。
- 保证可演进：监控告警、SSO、多租户隔离等后续能力可在不改核心结构的前提下接入。

### 1.2 设计原则

| 原则 | 说明 |
| --- | --- |
| 接口知识结构化 | OpenAPI 解析为结构化记录，检索/示例/试调用共用同一份数据，不依赖从自然语言答案中反解析 |
| 无状态服务 | 业务逻辑无状态，会话与状态落库，便于水平扩展 |
| 在线/离线隔离 | 索引摄入为离线任务，不阻塞在线问答；共享数据库时通过任务队列与读写分离控制资源 |
| 失败可降级 | 模型不可用时降级返回检索结果；单个知识源失败不影响全局 |
| 强引用可追溯 | 答案每个片段都绑定引用编号，引用可回溯到原文切片与来源 |
| 配置驱动 | 模型、切分、检索、白名单、同步周期等参数均通过配置中心/配置文件管理 |

## 2. 系统架构

### 2.1 分层架构

```
┌─────────────────────────────────────────────────────┐
│  接入层  Nginx（静态资源 / API 反向代理 / SSE 透传） │
├─────────────────────────────────────────────────────┤
│  前端层  Vue 3 + TypeScript（Element Plus / Pinia）  │
│          问答页 / 联调页 / 知识库管理 / 统计 / 账号   │
├─────────────────────────────────────────────────────┤
│  后端应用层  FastAPI                                 │
│  ┌──────────┬──────────┬──────────┬──────────────┐ │
│  │ 问答编排  │ 联调代理  │ 知识摄入  │ 账号/会话/反馈 │ │
│  └──────────┴──────────┴──────────┴──────────────┘ │
│  横切：Provider 适配 / 检索 / 切分 / 加密 / 审计 / 日志 │
├─────────────────────────────────────────────────────┤
│  存储层  MySQL 8（业务数据/元数据/全文） + Chroma（向量） / 本地文件(或 MinIO)  │
├─────────────────────────────────────────────────────┤
│  外部依赖  GitHub/Gitee API / 内网共享目录 / 内网模型网关 │
└─────────────────────────────────────────────────────┘
```

### 2.2 模块划分

| 模块 | 职责 | 对应需求 |
| --- | --- | --- |
| auth 账号模块 | 登录、JWT 签发与校验、角色控制 | FR-20 FR-21 |
| chat 问答编排 | 会话管理、问题改写、检索、上下文组装、流式生成、引用回填 | FR-01~FR-06 |
| retrieval 检索 | 向量检索、关键词检索、混合召回、重排 | FR-02 FR-04 |
| llm Provider 适配 | chat / embedding / rerank 统一接口与多适配器 | — |
| ingestion 知识摄入 | 知识源采集、解析、切分、Embedding、入库、同步任务 | FR-14~FR-19 |
| proxy 联调代理 | 接口检索、示例生成、试调用、凭证注入、白名单、脱敏、审计 | FR-07~FR-13 |
| knowledge 知识库管理 | 知识源 CRUD、文档与切片管理、索引重建、同步日志 | FR-14 FR-18 FR-19 |
| feedback 反馈闭环 | 点赞/点踩、纠错、未命中池、处理状态流转 | FR-05 FR-06 |
| stats 统计 | 问答/满意度/未命中/试调用指标聚合 | FR-22 |
| common 横切 | 配置、加密、日志、trace id、脱敏、异常、限流 | NFR 系列 |

### 2.3 部署拓扑

```
浏览器 ──HTTPS──> Nginx ──┬──> 静态前端文件
                          └──> FastAPI 后端（Uvicorn，多 worker）
                                   │
                                   ├──> MySQL 8（业务数据 + 切片元数据 + ngram 全文索引）
                                   ├──> Chroma 单节点服务（127.0.0.1:8001，向量索引）
                                   ├──> 本地文件目录 / MinIO
                                   └──> 内网模型网关 / GitHub / 共享目录
```

- 后端无状态，可按并发需求横向增加实例，Nginx 做负载均衡。
- Chroma 以独立 systemd 进程运行，所有 worker 通过 HTTP 访问，不共享进程内状态。
- 定时摄入任务由独立 worker 承担，避免与在线问答抢 CPU。

## 3. 核心流程设计

### 3.1 知识摄入流程（离线）

```
触发（定时 / 手动）
   │
   ▼
采集器（GitHub/Gitee API / 共享目录 / 上传文件）
   │
   ▼
解析器（按类型：PDF/Word/MD/Excel/Swagger/表设计）
   │
   ▼
清洗（去页眉页脚 / 去重复 / 编码归一）
   │
   ▼
切分（普通文档语义切分；接口按接口粒度；表设计保留表结构）
   │
   ▼
Embedding（Provider.embedding）
   │
   ▼
入库（MySQL 事务写 chunks 元数据与 api_endpoints + Chroma upsert 向量）
   │
   ▼
写同步日志与知识源状态
```

要点：
- 每个切片携带元数据：`source_id / doc_type / system / path / updated_at / chunk_index`。
- 增量同步以 `source + path + 内容 hash` 判断变更，仅重算变更切片。
- Swagger 解析同时产出文本切片（用于语义问答）与 `api_endpoints` 结构化记录（用于检索/示例/试调用）。

### 3.2 问答流程（在线）

```
用户提问 + session_id
   │
   ▼
会话校验 / 取历史
   │
   ▼
问题改写（多轮上下文 → 独立检索问题）
   │
   ▼
混合检索（Chroma 向量 TopK + MySQL ngram 全文）→ 合并去重
   │
   ▼
重排（rerank 模型或规则分数）
   │
   ▼
上下文组装（拼接检索片段，带 [n] 引用编号，控制 token 上限）
   │
   ▼
LLM 流式生成（Provider.chat，SSE 推送）
   │
   ▼
引用回填（答案中 [n] 映射到切片来源）
   │
   ▼
落库（message / 引用关系 / 检索日志）
```

要点：
- 重排后分数低于阈值时触发"无答案兜底"，返回相近条目并标记未命中。
- 模型异常时降级为直接返回检索片段与引用。
- 引用来源保留到切片粒度，前端可点开查看原文片段。

### 3.3 联调试调用流程

```
用户检索接口 → 查看 api_endpoints 详情
   │
   ▼
选择目标环境 → 表单化填参（依据参数定义）
   │
   ▼
提交试调用
   │
   ▼
后端校验：域名+环境白名单
   │ 不通过 ──> 403 + 拒绝原因
   ▼ 通过
取加密凭证 → 解密注入 header / query
   │
   ▼
服务端发起 HTTP 请求（超时/大小限制）
   │
   ▼
响应脱敏（正则 + 字段名规则）
   │
   ▼
返回状态码 / 耗时 / 响应体 / 脱敏说明
   │
   ▼
写审计日志（操作人、接口、参数摘要、结果）
```

要点：
- 前端不持有凭证、不直接访问目标系统。
- 写操作（POST/PUT/DELETE）需二次确认；配置层面可限制为仅允许读方法。

### 3.4 反馈与未命中闭环

```
用户点踩 / 纠错 / 标记未命中
   │
   ▼
feedback 表记录（message_id、类型、原因、补充文本）
   │
   ▼
未命中问题入 unanswerable_pool，状态=待处理
   │
   ▼
管理员处理：补充文档 / 调整知识源 / 标记已解决
   │
   ▼
触发该知识源增量同步，问题状态=已闭环
```

## 4. 数据模型概览

> 字段为概要，详细字段在详细设计中明确。业务数据与切片元数据位于同一 MySQL 8 实例（InnoDB/utf8mb4）；向量存于 Chroma 单节点服务的集合 `kb_chunks`。

### 4.1 账号与权限

| 表 | 关键字段 | 说明 |
| --- | --- | --- |
| users | id, username, password_hash, role(user/admin), status, created_at | 内置账号 |

### 4.2 会话与消息

| 表 | 关键字段 | 说明 |
| --- | --- | --- |
| sessions | id, user_id, title, created_at, updated_at | 会话 |
| messages | id, session_id, role(user/assistant), content, created_at, retries | 消息 |
| message_citations | id, message_id, chunk_id, ref_no | 回答与引用切片的关系 |
| retrieval_logs | id, message_id, query, topk_ids, scores, latency_ms | 检索审计 |

### 4.3 知识与索引

| 表 | 关键字段 | 说明 |
| --- | --- | --- |
| knowledge_sources | id, type(github/gitee/dir/upload), config(json), owner, status | 知识源 |
| documents | id, source_id, path, doc_type, content_hash, updated_at, status | 文档 |
| chunks | id, document_id, content, metadata(json), chunk_index | 文本切片与元数据；向量存于 Chroma（id=chunk_id） |
| api_endpoints | id, document_id, system, method, path, summary, parameters(json), responses(json), errors(json), examples(json) | 接口结构化记录 |
| sync_logs | id, source_id, status, success_cnt, fail_cnt, error_msg, started_at, finished_at | 同步日志 |

### 4.4 联调与审计

| 表 | 关键字段 | 说明 |
| --- | --- | --- |
| environments | id, name, base_url, credential_encrypted, allow_methods(json) | 测试环境与凭证 |
| whitelist | id, env_id, domain, path_pattern | 白名单规则 |
| proxy_audits | id, user_id, env_id, endpoint_id, method, path, req_summary, resp_status, latency_ms, created_at | 试调用审计 |

### 4.5 反馈与统计

| 表 | 关键字段 | 说明 |
| --- | --- | --- |
| feedback | id, message_id, user_id, type(up/down/correction), reason, text, created_at | 反馈 |
| unanswerable_pool | id, question, message_id, status(pending/resolved), handled_by, resolved_source_id, handled_at | 未命中池 |

## 5. 接口设计概览

> 统一前缀 `/api/v1`，除登录外均需 JWT；SSE 接口返回 `text/event-stream`。详细接口契约在详细设计阶段输出。

### 5.1 账号 `auth`

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| POST | `/auth/login` | 登录，返回 JWT |
| POST | `/auth/logout` | 注销（前端清 token） |
| GET | `/auth/me` | 当前用户信息 |

### 5.2 问答 `chat`

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| POST | `/chat/sessions` | 新建会话 |
| GET | `/chat/sessions` | 会话列表 |
| GET | `/chat/sessions/{id}/messages` | 历史消息 |
| POST | `/chat/sessions/{id}/messages:stream` | 流式提问（SSE） |
| DELETE | `/chat/sessions/{id}` | 删除会话 |

### 5.3 联调 `proxy`

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/proxy/endpoints` | 接口检索（关键词/语义） |
| GET | `/proxy/endpoints/{id}` | 接口详情 |
| POST | `/proxy/endpoints/{id}/examples` | 生成调用示例（按语言） |
| GET | `/proxy/environments` | 可用环境列表（不含凭证） |
| POST | `/proxy/endpoints/{id}/invoke` | 试调用 |
| GET | `/proxy/audits` | 试调用审计（管理员） |

### 5.4 知识库 `knowledge`

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET/POST/PUT/DELETE | `/knowledge/sources` | 知识源管理 |
| POST | `/knowledge/documents/upload` | 上传文件 |
| POST | `/knowledge/sources/{id}/sync` | 手动触发同步 |
| GET | `/knowledge/sources/{id}/sync-logs` | 同步日志 |
| GET | `/knowledge/chunks/{id}` | 切片详情（用于引用查看） |
| POST | `/knowledge/index/rebuild` | 重建索引（管理员） |

### 5.5 反馈 `feedback`

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| POST | `/feedback` | 提交反馈 |
| GET | `/feedback/unanswerable` | 未命中池（管理员） |
| PUT | `/feedback/unanswerable/{id}` | 处理未命中问题 |

### 5.6 统计 `stats`

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/stats/overview` | 概览指标 |
| GET | `/stats/unanswerable-top` | 未命中 TopN |

## 6. 关键模块设计要点

### 6.1 LLM Provider 适配层

```
LLMProvider（抽象接口）
  ├─ chat(messages, **opts) -> AsyncIterator[str]
  ├─ embedding(texts) -> List[Vector]
  └─ rerank(query, docs) -> List[ScoredDoc]

适配器实现：
  ├─ OpenAICompatibleProvider（base_url + api_key + headers）
  └─ InternalCustomProvider（自定义请求体/响应体 + header 鉴权）
```

- 通过配置 `llm.provider` 选择实现；内网网关协议定稿后仅需新增适配器。
- chat 统一返回流式迭代器，上层不感知底层协议差异。

### 6.2 检索与混合召回

- 向量检索：Chroma collection `kb_chunks` 的 `query()`，`hnsw:space=cosine`，TopK 可调。
- 关键词检索：MySQL 8 `MATCH(content) AGAINST (? IN NATURAL LANGUAGE MODE)`，`chunks.content` 建 ngram 全文索引；path、summary、表名等结构化字段用普通索引或 `LIKE` 前缀匹配。
- ngram 分词对短词/英文标识符召回不足时回退 `LIKE`。
- 合并去重后按 `w1*vector_score + w2*keyword_score` 融合，再经 rerank 精排。
- 检索阈值、TopK、权重均配置化，便于用评测集调优。

### 6.3 切分策略

| 文档类型 | 切分方式 |
| --- | --- |
| Markdown | 按标题层级切分，保留章节路径 |
| PDF/Word | 按段落 + 语义长度阈值（默认 512 token，重叠 64） |
| Excel | 按 sheet + 行块切分，保留表头 |
| Swagger/OpenAPI | 按接口粒度切分文本 + 同步写入 api_endpoints |
| 表设计文档 | 按表切分，结构化保留表名/字段/注释 |

切分参数（块大小、重叠、是否按结构切分）按文档类型配置。

### 6.4 凭证与安全

- 凭证使用 `AES-GCM` 加密，密钥通过环境变量注入，不入库、不写日志。
- 试调用请求体/响应体在审计日志中仅存摘要（hash + 字段名集合），不存明文。
- 响应脱敏：基于正则（手机号/身份证/邮箱）+ 字段名黑名单（token/password/secret 等）。
- 上传限制：文件类型白名单、单文件大小上限、总量配额。
- 限流：按用户与全局限流（令牌桶），防止试调用与高频问答压垮下游。

## 7. 非功能实现要点

| 非功能 | 实现方式 |
| --- | --- |
| 性能 | 检索与生成分离；Chroma HNSW 向量索引 + MySQL ngram 全文；生成走 SSE 流式；热点接口结果可短期缓存 |
| 并发扩展 | 后端无状态，多实例部署；写入依赖数据库事务与乐观锁 |
| 可用性 | 模型超时降级、单知识源隔离重试、数据库连接池、关键接口幂等 |
| 可观测 | 结构化日志（JSON）、每个请求 trace id、Prometheus 指标预留（QPS/延迟/错误率） |
| 合规 | 生产模型走内网网关；上传与日志敏感信息脱敏；凭证最小权限 |

## 8. 可扩展点

| 扩展点 | 预留方式 |
| --- | --- |
| 新增模型提供方 | 实现 `LLMProvider` 接口并在配置中注册 |
| 新增知识源 | 实现采集器接口（`Collector`），配置驱动注册 |
| 向量库可替换 | 抽象 `VectorStore` 接口，当前实现 Chroma 单节点服务，可替换 pgvector/Milvus/ES |
| SSO 接入 | 保留 `auth` 模块 OAuth2/OIDC 扩展位 |
| 系统监控告警接入 | `common.metrics` 已统一指标输出，后续独立服务消费 |
| 多租户隔离 | 所有业务表带 `tenant_id` 预留位（当前统一固定值） |

## 9. 与需求的追溯

| 模块/流程 | 覆盖的 FR |
| --- | --- |
| chat + retrieval + Provider | FR-01~FR-06 |
| proxy + api_endpoints | FR-07~FR-13 |
| ingestion + knowledge | FR-14~FR-19 |
| auth | FR-20 FR-21 |
| stats | FR-22 |
| common.metrics | FR-23 |

非功能覆盖见第 7 节，对应 proposal.md 第 6 节。
