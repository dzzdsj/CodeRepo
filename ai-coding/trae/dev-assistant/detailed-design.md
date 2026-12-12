# AI 研发助手 详细设计文档

| 项目 | 内容 |
| --- | --- |
| 文档版本 | v0.2 |
| 状态 | 待评审 |
| 上游文档 | proposal.md（需求提案）、design.md（概要设计） |
| 技术栈 | Python 3.11 + FastAPI / Vue 3 + TypeScript / MySQL 8.0+ / Chroma 1.x（单节点服务） / APScheduler |
| 部署形态 | 内网 Linux 服务器直接部署 |
| 变更说明 | v0.2 存储由 PostgreSQL+pgvector 调整为 MySQL 8 + Chroma 单节点服务 |

> 本文档为详细设计，明确系统分层、各模块类/接口职责、数据库 DDL、RESTful API 契约、关键流程伪代码、UI 结构与安全机制。技术组件严格限定在已确认技术栈内；可选扩展能力统一放在第 11 节并标注「非本期」，不进入主架构。

---

## 1. 文档概述

### 1.1 目的

为 AI 研发助手的开发与测试提供可执行的设计依据，确保实现与 proposal.md 中的功能需求（FR-01 ~ FR-23）和非功能需求（NFR-01 ~ NFR-07）逐条对应。

### 1.2 范围

- 后端：账号、问答编排、检索、知识摄入、联调代理、反馈、统计、公共横切。
- 前端：问答、联调、知识库管理、反馈、统计、账号页面。
- 数据库：MySQL 8 业务表（含切片元数据与全文索引）+ Chroma 向量集合。
- 外部对接：GitHub/Gitee API、内网共享目录、内网模型网关（可插拔）。

### 1.3 参考文档

| 文档 | 说明 |
| --- | --- |
| proposal.md | 需求提案，功能与非功能需求来源 |
| design.md | 概要设计，架构与模块划分来源 |

### 1.4 术语

| 术语 | 含义 |
| --- | --- |
| RAG | Retrieval-Augmented Generation，检索增强生成 |
| Provider | 大模型提供方适配器，统一 chat/embedding/rerank 能力 |
| Chunk | 文档切分后的最小检索单元 |
| api_endpoint | Swagger/OpenAPI 解析出的接口结构化记录 |
| 白名单 | 试调用允许的域名+环境+路径规则 |

---

## 2. 系统总体架构

### 2.1 分层架构

```
┌──────────────────────────────────────────────────────┐
│ 接入层  Nginx（静态资源 / API 反向代理 / SSE 透传）   │
├──────────────────────────────────────────────────────┤
│ 前端层  Vue 3 + TypeScript + Element Plus + Pinia     │
│         路由：/login /chat /proxy /knowledge ...      │
├──────────────────────────────────────────────────────┤
│ 后端应用层  FastAPI（Uvicorn，多 worker）              │
│  ┌────────┬────────┬──────────┬────────┬──────────┐ │
│  │ auth   │ chat   │ retrieval│ proxy  │ knowledge│ │
│  └────────┴────────┴──────────┴────────┴──────────┘ │
│  ┌────────┬────────┬──────────┬────────┐            │
│  │ingestion│feedback│ stats   │ common │            │
│  └────────┴────────┴──────────┴────────┘            │
├──────────────────────────────────────────────────────┤
│ 存储层  MySQL 8（业务数据 + 切片元数据 + 全文索引）  │
│         Chroma 单节点服务（向量索引）                 │
│         本地文件目录（上传/解析产物）                 │
├──────────────────────────────────────────────────────┤
│ 外部依赖  GitHub/Gitee API / 内网共享目录 / 内网模型网关 │
└──────────────────────────────────────────────────────┘
```

### 2.2 部署拓扑

```
浏览器 ──HTTPS──> Nginx ──┬──> 前端静态文件（/dist）
                          └──> FastAPI（Uvicorn 多 worker）
                                   │
                                   ├──> MySQL 8（127.0.0.1:3306）
                                   ├──> Chroma 服务（127.0.0.1:8001）
                                   ├──> 本地文件目录 /data/dev-assistant/files
                                   └──> 内网模型网关 / GitHub / 共享目录
```

- 后端无状态，可水平扩展；Nginx 负责负载均衡与静态资源。
- Chroma 以独立 systemd 进程运行（`chroma run --host 127.0.0.1 --port 8001`），不是进程安全的库内嵌使用；所有后端 worker 统一通过 HTTP 访问，不共享进程内状态。
- 定时摄入由 APScheduler 在独立进程中运行，避免占用在线请求资源。

---

## 3. 功能模块详细设计

### 3.1 auth 账号模块

**职责**：内置账号登录、JWT 签发与校验、角色控制。

**核心组件**：

| 组件 | 说明 |
| --- | --- |
| `AuthService` | 登录验证、JWT 签发、密码哈希（bcrypt） |
| `JWTBearer` | FastAPI 依赖，从 `Authorization: Bearer` 解析并校验 token |
| `RoleChecker` | 依赖注入，校验当前用户角色是否满足接口要求 |
| `UserRepo` | users 表 CRUD |

**关键设计**：

- 密码使用 `bcrypt` 哈希存储，不存明文。
- JWT payload：`{sub: user_id, role, exp}`，HS256 签名，密钥来自环境变量 `JWT_SECRET`。
- token 有效期：access token 2 小时（可配置）；不设 refresh token，过期重新登录（满足部门级内网使用）。
- 角色：`user`（普通研发）、`admin`（管理员）。

**接口**：见第 6.1 节。

**伪代码**：

```python
class AuthService:
    def login(self, username, password) -> str:
        user = UserRepo.get_by_username(username)
        if not user or not bcrypt.verify(password, user.password_hash):
            raise AuthError("用户名或密码错误")
        if user.status != "active":
            raise AuthError("账号已禁用")
        return jwt.encode({"sub": user.id, "role": user.role}, JWT_SECRET, expires=2h)

    def get_current_user(self, token) -> User:
        payload = jwt.decode(token, JWT_SECRET)
        return UserRepo.get_by_id(payload["sub"])
```

---

### 3.2 chat 问答编排模块

**职责**：会话管理、问题改写、检索编排、上下文组装、流式生成、引用回填、消息落库。对应 FR-01 ~ FR-06。

**核心组件**：

| 组件 | 说明 |
| --- | --- |
| `SessionService` | 会话 CRUD、标题生成 |
| `ChatOrchestrator` | 问答主流程编排 |
| `QueryRewriter` | 多轮问题改写（基于历史上下文） |
| `ContextAssembler` | 检索结果组装为带引用的上下文 |
| `StreamingResponse` | SSE 流式输出 |
| `CitationMapper` | 引用编号与切片映射 |

**问答流程**（见 design.md 3.2，补充细节）：

1. 取最近 N 轮历史（默认 10 轮，可配置）。
2. 问题改写：将多轮上下文 + 当前问题提交给 `Provider.chat`，要求输出独立检索问句；若 LLM 不可用则直接使用原问题。
3. 调用 `retrieval` 模块做混合检索。
4. 重排后分数低于 `RETRIEVAL_THRESHOLD`（默认 0.4，可配置）→ 触发无答案兜底。
5. 上下文组装：按切片顺序拼接，每个切片前加 `[n]`，控制总 token ≤ `MAX_CONTEXT_TOKENS`（默认 8000，可配置）。
6. 系统提示词注入：要求模型仅基于上下文回答、不编造、引用用 `[n]` 标注。
7. `Provider.chat` 流式返回，逐 token 通过 SSE 推送。
8. 流式结束后：正则提取答案中的 `[n]`，映射到对应切片，写 `message_citations`。
9. 整条消息与检索日志落库。

**降级策略**：
- 模型超时/报错 → 返回"模型服务异常，以下为检索到的相关内容"，直接输出 TopK 切片原文与引用。
- 检索为空 → 返回兜底话术 + 推荐相近条目（关键词模糊匹配 Top5）。

**伪代码**：

```python
class ChatOrchestrator:
    async def answer(self, session_id, user_id, question):
        session = SessionService.get(session_id, user_id)
        history = MessageRepo.list_by_session(session_id, limit=10)
        rewritten = QueryRewriter.rewrite(question, history)  # 失败则用原问题

        chunks = await RetrievalService.search(rewritten, top_k=10)
        chunks = Reranker.rerank(rewritten, chunks)  # 失败则保留原序

        if not chunks or chunks[0].score < RETRIEVAL_THRESHOLD:
            yield "未找到相关内容，以下为相近条目：..."
            return

        context, citations = ContextAssembler.assemble(chunks, MAX_CONTEXT_TOKENS)
        prompt = SYSTEM_PROMPT + context + "\n用户问题：" + question

        full = ""
        async for token in Provider.chat_stream(prompt, history):
            full += token
            yield sse(token)

        refs = CitationMapper.extract(full, citations)
        MessageRepo.create(session_id, "user", question)
        msg = MessageRepo.create(session_id, "assistant", full)
        CitationRepo.create_batch(msg.id, refs)
```

---

### 3.3 retrieval 检索模块

**职责**：向量检索、关键词检索、混合召回、重排。

**核心组件**：

| 组件 | 说明 |
| --- | --- |
| `VectorSearcher` | Chroma 向量检索（集合 `kb_chunks`，余弦距离） |
| `KeywordSearcher` | MySQL 8 ngram 全文检索 |
| `HybridRetriever` | 合并去重 + 分数融合 |
| `Reranker` | 重排（Provider.rerank 或规则分数） |

**检索策略**：

- 向量：调用 Chroma `collection.query(query_embeddings=[...], n_results=k, where={...})`；集合名 `kb_chunks`，创建时指定 `hnsw:space=cosine`。
- 关键词：`SELECT id, content FROM chunks WHERE MATCH(content) AGAINST (? IN NATURAL LANGUAGE MODE) LIMIT k`；`chunks` 表建 `FULLTEXT KEY ft_chunks_content (content) WITH PARSER ngram`。
- 分词说明：`ngram_token_size` 默认 2（实例级参数，需在 my.cnf 配置并重启）；中文短词或英文标识符检索效果不足时回退 `LIKE '%kw%'`（可配置开关）。
- 过滤条件：`system` / `doc_type` / `document_id` 等过滤走 MySQL 元数据表（`documents`、`chunks`），或走 Chroma `where` 条件（元数据中冗余 `system`、`doc_type`、`document_id`）。
- 候选放大：向量与关键词各路按 `top_k × candidate_multiplier` 召回（上限 100），融合后仍截断为 `top_k`，在上下文长度不变的前提下提升召回率。
- 查询向量缓存：同一查询文本按 `provider + model + dim + query` 做 TTL + LRU 缓存（默认 60 秒 / 512 条），减少重复 embedding 调用；`cache_ttl_seconds=0` 可关闭。
- 重排融合：`score = 融合分 × (1 - rerank_weight) + 重排分 × rerank_weight`（默认 0.3），避免重排噪声完全覆盖混合召回信号。
- 调优结论（评测集 v1，30 条用例，12 篇语料，本地 mock 模型）：

| 版本 | 向量/关键词权重 | 重排权重 | 阈值 | 命中率@1 | 命中率@3 | MRR |
| --- | --- | --- | --- | --- | --- | --- |
| 基线 | 0.7 / 0.3 | 1.0（覆盖） | 0.4 | 53.33% | 73.33% | 0.6633 |
| 调优后 | 0.2 / 0.8 | 0.3（融合） | 0.3 | 93.33% | 100.00% | 0.9667 |

- 说明：本地 mock embedding/rerank 下关键词召回更可靠，故权重向关键词倾斜；接入真实语义模型后应复跑 `python -m evaluation --baseline` 再决定是否回调权重。引用准确率依赖真实 chat 模型产生 `[n]` 引用，mock 下报告显示「跳过」，不作为本地验收依据；当前语料单篇均小于 `chunk_size`，调整切分参数对本评测集无影响。
- 融合：`score = w1 * (1 - vector_distance) + w2 * keyword_score`，`w1=0.7, w2=0.3`（可配置）。
- 去重：按 `chunk_id` 合并，取最高分。
- 重排：若 Provider 支持 rerank 则调用；否则跳过，保持融合顺序。

**配置项**：`RETRIEVAL_TOP_K=10`、`RETRIEVAL_THRESHOLD=0.4`、`VECTOR_WEIGHT=0.7`、`KEYWORD_WEIGHT=0.3`、`RERANK_TOP_N=6`。

---

### 3.4 llm Provider 适配层

**职责**：屏蔽不同模型网关的协议差异，对外提供统一接口。

**抽象接口**：

```python
class LLMProvider(ABC):
    @abstractmethod
    async def chat(self, messages, **opts) -> str: ...

    @abstractmethod
    async def chat_stream(self, messages, **opts) -> AsyncIterator[str]: ...

    @abstractmethod
    async def embedding(self, texts: List[str]) -> List[List[float]]: ...

    @abstractmethod
    async def rerank(self, query, docs) -> List[ScoredDoc]: ...
```

**内置适配器**：

| 适配器 | 说明 |
| --- | --- |
| `OpenAICompatibleProvider` | 适配 `/v1/chat/completions`、`/v1/embeddings`，支持自定义 base_url 与 header |
| `InternalCustomProvider` | 适配内网自定义 HTTP 协议，支持自定义请求体/响应体与 header 鉴权 |
| `MockProvider` | 开发/测试用，返回固定内容，不依赖外部服务 |

**配置驱动**：

```yaml
llm:
  provider: openai_compatible   # openai_compatible / internal_custom / mock
  base_url: https://internal-gateway/v1
  api_key: ${LLM_API_KEY}
  headers:
    X-Internal-Auth: ${INTERNAL_AUTH_HEADER}
  chat_model: internal-chat-v1
  embedding_model: internal-embedding-v1
  timeout: 60
```

- 通过 `provider` 字段选择实现，开发期与生产期仅改配置。
- `chat_stream` 统一返回异步字符串迭代器，上层不感知协议。

---

### 3.5 ingestion 知识摄入模块

**职责**：知识源采集、文档解析、切分、Embedding、入库、增量同步。对应 FR-14 ~ FR-19。

**核心组件**：

| 组件 | 说明 |
| --- | --- |
| `Collector`（抽象） | 知识源采集器 |
| `GithubCollector` / `GiteeCollector` / `DirCollector` / `UploadCollector` | 各来源实现 |
| `Parser`（抽象） | 文档解析器 |
| `MarkdownParser` / `PdfParser` / `WordParser` / `ExcelParser` / `SwaggerParser` / `TableDesignParser` | 各类型实现 |
| `Chunker` | 切分策略（按类型） |
| `EmbeddingService` | 批量 Embedding |
| `Indexer` | MySQL 事务写入切片与接口记录 + Chroma 向量 upsert |
| `SyncService` | 增量同步编排 + APScheduler 触发 |

**采集器接口**：

```python
class Collector(ABC):
    @abstractmethod
    def list_files(self, source) -> List[FileMeta]: ...
    @abstractmethod
    def read_file(self, source, path) -> bytes: ...
```

- `FileMeta`：`path`, `content_hash`, `updated_at`。
- 增量判定：`content_hash` 与 `documents.content_hash` 比对，相同则跳过，不同则重新解析。

**解析与切分策略**：

| 文档类型 | 解析器 | 切分方式 |
| --- | --- | --- |
| Markdown | `MarkdownParser` | 按标题层级切分，保留章节路径 |
| PDF | `PdfParser`（pdfplumber/pymupdf） | 段落 + 512 token 块，重叠 64 |
| Word | `WordParser`（python-docx） | 段落 + 512 token 块 |
| Excel | `ExcelParser`（openpyxl） | 按 sheet + 行块，保留表头 |
| Swagger/OpenAPI | `SwaggerParser` | 按接口粒度切分文本 + 写 `api_endpoints` |
| 表设计文档 | `TableDesignParser` | 按表切分，结构化保留表名/字段/注释（支持 SQL DDL 与 Markdown 字段表） |

**Swagger 解析产出**：

- 每个接口一条 `api_endpoints` 记录：`system, method, path, summary, description, parameters(json), responses(json), errors(json), examples(json), updated_at`。
- 同时生成文本切片（method+path+summary+参数描述+响应描述）用于语义问答。

**同步流程**：

```
SyncService.sync(source_id):
  meta_list = Collector(source).list_files()
  for meta in meta_list:
      doc = DocumentRepo.get_by_source_path(source_id, meta.path)
      if doc and doc.content_hash == meta.content_hash: continue
      raw = Collector(source).read_file(meta.path)
      doc_type = detect_type(meta.path)
      parser = get_parser(doc_type)
      parsed = parser.parse(raw)
      chunks = Chunker.chunk(parsed, doc_type)
      vectors = Provider.embedding([c.content for c in chunks])  # 批量
      Indexer.index(source_id, meta, parsed, chunks, vectors)  # 先 MySQL 事务，再 Chroma upsert
  write_sync_log(source_id, success, fail)
```

**写入顺序与双写补偿**：

1. 先写 MySQL：`documents` / `chunks` / `api_endpoints` 在单个事务内提交；`chunks` 只存正文与元数据，不含向量列。
2. 再 upsert Chroma：`collection.upsert(ids=[str(chunk_id)], embeddings=[...], documents=[chunk_content], metadatas=[{source_id, document_id, doc_type, system, path, chunk_index}])`，即 `id=chunk_id 字符串`、`document=切片正文`。
3. 失败补偿：Chroma 写入失败时把 `documents.status` 置为 `index_failed`，MySQL 已提交的切片元数据回滚代价高，故不回滚；由补偿任务按状态重试（见第 11 节对账项与 task.md M1-14）。补偿在每日调度任务末尾自动执行，也可通过 `POST /knowledge/reconciliation` 手动触发，返回重试/恢复/失败数与孤儿向量清理数量。
4. 删除文档：MySQL 按外键级联清理 `chunks` / `api_endpoints`，同时调用 Chroma 按 `where={"document_id": ...}` 删除对应向量。
5. 停用/启用文档：停用仅删除该文档向量并置 `status=disabled`，切片保留；启用时按已有切片重新索引，无切片则先解析再索引。

**调度**：APScheduler，默认每日 02:00 全量扫描各知识源（增量判定），支持管理员手动触发。配置项 `scheduler.enabled / hour / minute / timezone`，可由 `APP__SCHEDULER__*` 环境变量覆盖；仅当 `enabled=true` 时应用启动阶段注册每日任务，退出时停止调度器。

**失败隔离**：单个文件解析失败记录到 `sync_logs`，不中断整批；单个知识源失败不影响其他知识源。

---

### 3.6 knowledge 知识库管理模块

**职责**：知识源 CRUD、文档与切片管理、索引重建、同步日志。

**核心组件**：`KnowledgeSourceService`、`DocumentService`、`ChunkService`、`IndexRebuildService`。

**索引重建**：按 `source_id` 删除 Chroma 中 `where={"source_id": ...}` 的记录后重建；MySQL 侧旧切片保留到新索引就绪后再清理（可配置），避免重建期间该知识源完全不可检索。全局重建同理，仅清理范围扩大到全部集合记录。

**切片查看**：管理员可查看切片内容、来源、命中次数，用于调优切分参数。

---

### 3.7 proxy 联调代理模块

**职责**：接口检索、调用示例生成、测试环境试调用、凭证注入、白名单校验、脱敏、审计。对应 FR-07 ~ FR-13。

**核心组件**：

| 组件 | 说明 |
| --- | --- |
| `EndpointSearchService` | 接口检索（语义+结构化） |
| `ExampleGenerator` | 生成 curl/Postman/Java/Python 调用示例 |
| `InvokeService` | 试调用主流程 |
| `CredentialService` | 凭证加密存取 |
| `WhitelistService` | 白名单校验 |
| `Desensitizer` | 响应脱敏 |
| `AuditService` | 试调用审计 |

**接口检索**：
- 语义：对 `api_endpoints.summary + description + parameters_text` 做向量检索。
- 结构化：按 `method/path/system` 精确或前缀匹配。
- 合并后返回接口详情列表。
- 实现说明：向量检索仅对 `doc_type=swagger` 的切片执行，按切片首行 `METHOD /path` 归并到接口维度；再与接口文本的关键词匹配按 `vector_weight / keyword_weight` 加权融合。Chroma 不可用或未命中时自动退化为结构化 + 关键词检索。

**示例生成**：
- 不依赖大模型，直接基于 `api_endpoints.parameters/responses` 用模板渲染，保证准确性与可复现。
- 支持语言：curl、Postman Collection JSON、Java（OkHttp）、Python（requests）。

**试调用流程**（见 design.md 3.3，补充细节）：

1. 校验 `endpoint_id` 与 `env_id` 存在。
2. 白名单校验：`WhitelistService.check(env_id, endpoint.method, endpoint.path)`，规则为域名前缀匹配 + 方法匹配 + 路径前缀/通配。
3. 取凭证：`CredentialService.get(env_id)`，AES-GCM 解密后注入 header 或 query（按环境配置）。
4. 参数校验：按 `api_endpoints.parameters` 校验必填、类型。
5. 发起 HTTP 请求：`httpx.AsyncClient`，超时 30s，响应体上限 10MB。
6. 脱敏：`Desensitizer.apply(resp_body)`，规则见第 8 节。
7. 审计：写 `proxy_audits`，`req_summary` 仅存参数字段名集合与 hash，不存值。
8. 返回：`status_code, latency_ms, headers(脱敏), body(脱敏)`。

**写操作保护**：`method` 为 POST/PUT/DELETE 时，前端需二次确认；环境可配置 `allow_methods` 限制仅允许 GET。

**凭证加密**：`AES-256-GCM`，密钥 `ENCRYPTION_KEY`（环境变量，32 字节），nonce 随机生成并与密文同存。凭证内容形如 `{ "headers": {...}, "query": {...} }`，仅试调用时解密注入，接口与页面只返回 `credential_masked`。

---

### 3.8 feedback 反馈闭环模块

**职责**：反馈记录、未命中池、处理流转。对应 FR-05、FR-06。

**状态流转**：

```
未命中问题创建（pending）
    │
    ▼
管理员处理：补充文档/调知识源（handling）
    │
    ▼
触发知识源同步 → 标记 resolved（resolved）
```

- `feedback` 记录用户对单条消息的反馈（up/down/correction + 原因 + 文本）。
- `unanswerable_pool` 记录未命中问题，管理员可批量处理。
- 入池时机：问答检索判定兜底（无可靠结果）时自动写入，`status=pending`，同一条助手消息幂等（重复记录复用既有条目）。
- 状态流转：`pending → handling`（标记处理中）或直接 `resolved`（补齐知识源后闭环）；非 `pending` 记录 `handled_by/handled_at`；`resolved` 可关联 `resolved_source_id`；重新打开回 `pending` 时清空处理人与关联知识源。
- 反馈统计：按反馈类型（up/down/correction）与原因标签聚合，支持日期范围。
- 纠错明细：列出 `correction` 反馈并带出原问题、原答案、原因与补充说明；答案侧标记「待改进」由纠错反馈推导，不额外修改 `messages` 表结构。

---

### 3.9 stats 统计模块

**职责**：聚合问答、满意度、未命中、试调用指标。对应 FR-22。

**聚合方式**：定时任务（每日）对 `messages / feedback / unanswerable_pool / proxy_audits` 做 COUNT/GROUP BY，结果缓存至 `stats_daily` 表（避免实时大表扫描）。

**指标**：
- 问答量、活跃用户数、平均会话轮数
- 满意度（up / (up+down)）
- 未命中 TopN 问题
- 试调用成功率、平均耗时、TopN 失败接口

**实现说明**：
- 统计日按 `SCHEDULER_TIMEZONE` 的 00:00–23:59:59 换算为 UTC 区间查询，与数据库存储口径一致。
- 口径：问答量取当日 `messages.role=user` 条数；活跃用户取当日有消息的会话去重用户数；满意度 = `up/(up+down)`；未命中取当日入池条数；试调用成功率 = 2xx 审计数 / 当日审计总数（无数据记 `null`）。
- 按 `stat_date` 唯一键幂等 upsert，重复聚合不会产生多行。
- 每日调度在知识源同步任务后 30 分钟执行，默认聚合调度时区下的昨天；管理员可通过手动接口按日期回补。
- 概览接口默认返回最近 7 天（截至昨天）：总量按明细表实时统计，趋势取 `stats_daily`；未命中与失败接口各取 Top5。

---

### 3.10 common 横切模块

| 子模块 | 职责 |
| --- | --- |
| `config` | 配置加载（YAML + 环境变量覆盖） |
| `crypto` | AES-GCM 加解密、bcrypt 密码哈希 |
| `logger` | 结构化 JSON 日志，注入 trace id |
| `trace` | 请求级 trace id 中间件 |
| `errors` | 统一异常与错误码（见第 6.7 节） |
| `ratelimit` | 令牌桶限流（按用户 + 全局） |
| `desensitize` | 脱敏规则引擎 |
| `metrics` | 进程内 QPS/延迟/错误率聚合，Prometheus text 输出 |

**指标输出（FR-23）**：`GET /api/v1/metrics`（无需鉴权，仅暴露路由级聚合，不含用户与业务数据），Prometheus text exposition 0.0.4 格式。

| 指标 | 类型 | 标签 | 口径 |
| --- | --- | --- | --- |
| `dev_assistant_http_requests_total` | counter | method / path / status | HTTP 请求总数，QPS = `rate(...[1m])` |
| `dev_assistant_http_errors_total` | counter | method / path | 响应状态 ≥500 的总数，错误率 = errors / requests |
| `dev_assistant_http_request_duration_seconds_sum` / `_count` | summary | method / path / status | 延迟秒数总和与次数，平均延迟 = sum / count |
| `dev_assistant_up` | gauge | - | 存活标识，固定为 1 |

`path` 使用路由模板（如 `/api/v1/chat/sessions/{session_id}`）以控制标签基数；抓取端点自身不计入指标。

---

## 4. UI 设计

### 4.1 信息架构

```
/login                    登录页
/                         重定向至 /chat
/chat                     问答主页（左侧会话列表 + 右侧对话区）
/proxy                    联调主页（接口检索 + 详情 + 试调用）
/knowledge                知识库管理（管理员）
  /knowledge/sources      知识源列表与配置
  /knowledge/documents    文档与切片浏览
  /knowledge/sync-logs    同步日志
/feedback                 未命中池与反馈（管理员）
/stats                    使用统计（管理员）
/settings                 账号与环境配置（管理员）
```

### 4.2 页面说明

| 页面 | 关键元素 | 交互 |
| --- | --- | --- |
| 登录 | 账号、密码、登录按钮 | 登录成功存 JWT，跳转 /chat |
| 问答 | 左侧会话列表（新建/删除）、右侧消息流（含引用卡片）、输入框（流式输出、停止按钮） | 引用点击弹出原文片段；点踩/纠错按钮 |
| 联调 | 顶部检索框、接口列表、接口详情面板（参数/响应/示例 Tab）、试调用区（环境选择+表单+结果） | 选环境后渲染参数表单；试调用结果展示状态码/耗时/响应 |
| 知识库 | 知识源表格、上传按钮、同步状态、切片浏览 | 手动触发同步；查看切片命中情况 |
| 反馈 | 未命中问题列表、处理操作 | 标记处理、关联知识源 |
| 统计 | 指标卡片、图表 | 按时间范围筛选 |
| 设置 | 环境与凭证、白名单、账号管理 | 凭证仅显示掩码；白名单增删 |

### 4.3 视觉与交互规范

- 组件库：Element Plus，扁平化、极简、中台风格。
- 流式输出：Markdown 实时渲染，代码块高亮；生成中显示停止按钮。
- 引用卡片：显示文档标题、路径、更新时间、片段内容预览。
- 反馈按钮：每条回答下方点赞/点踩，点踩弹出原因标签。
- 试调用写操作：POST/PUT/DELETE 弹确认框。

---

## 5. 数据库设计

### 5.1 ER 图

```mermaid
erDiagram
    users ||--o{ sessions : owns
    sessions ||--o{ messages : contains
    messages ||--o{ message_citations : has
    chunks ||--o{ message_citations : cited
    messages ||--o{ feedback : receives
    messages ||--o{ retrieval_logs : produces
    knowledge_sources ||--o{ documents : has
    documents ||--o{ chunks : split_into
    documents ||--o{ api_endpoints : defines
    knowledge_sources ||--o{ sync_logs : produces
    environments ||--o{ whitelist : has
    environments ||--o{ proxy_audits : has
    api_endpoints ||--o{ proxy_audits : invoked_by
    feedback ||--o| unanswerable_pool : escalates_to
```

### 5.2 完整 DDL

```sql
-- 实例级参数：ngram_token_size 建议设为 2（在 my.cnf 的 [mysqld] 段配置并重启生效，属实例级参数）
-- 存储分工：MySQL 保存业务数据、切片正文与元数据、全文索引；向量存于 Chroma 集合 kb_chunks

-- ===== 账号 =====
CREATE TABLE users (
    id            BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    username      VARCHAR(64) NOT NULL,
    password_hash VARCHAR(255) NOT NULL,
    role          VARCHAR(16) NOT NULL DEFAULT 'user',   -- user / admin
    status        VARCHAR(16) NOT NULL DEFAULT 'active', -- active / disabled
    created_at    DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    updated_at    DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    PRIMARY KEY (id),
    UNIQUE KEY uk_users_username (username)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- ===== 知识与索引 =====
CREATE TABLE knowledge_sources (
    id          BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    type        VARCHAR(32) NOT NULL,  -- github / gitee / dir / upload
    config      JSON NOT NULL,         -- 各类型特有配置
    name        VARCHAR(128) NOT NULL,
    owner       VARCHAR(64),
    status      VARCHAR(16) NOT NULL DEFAULT 'active',
    created_at  DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    updated_at  DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    PRIMARY KEY (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE documents (
    id              BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    source_id       BIGINT UNSIGNED NOT NULL,
    path            VARCHAR(512) NOT NULL,
    doc_type        VARCHAR(32) NOT NULL,  -- markdown/pdf/word/excel/swagger/table
    content_hash    VARCHAR(64) NOT NULL,
    status          VARCHAR(16) NOT NULL DEFAULT 'active',  -- active/disabled/index_failed
    updated_at      DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    PRIMARY KEY (id),
    UNIQUE KEY uk_documents_source_path (source_id, path),
    KEY idx_documents_source (source_id),
    CONSTRAINT fk_documents_source FOREIGN KEY (source_id) REFERENCES knowledge_sources(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE chunks (
    id              BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    document_id     BIGINT UNSIGNED NOT NULL,
    content         TEXT NOT NULL,
    metadata        JSON NULL,             -- MySQL 8 JSON 列不支持 DEFAULT，默认值由应用层写入 {}
    chunk_index     INTEGER NOT NULL,
    created_at      DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    PRIMARY KEY (id),
    KEY idx_chunks_document (document_id),
    FULLTEXT KEY ft_chunks_content (content) WITH PARSER ngram,
    CONSTRAINT fk_chunks_document FOREIGN KEY (document_id) REFERENCES documents(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE api_endpoints (
    id              BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    document_id     BIGINT UNSIGNED NOT NULL,
    system          VARCHAR(128),
    method          VARCHAR(8) NOT NULL,
    path            VARCHAR(512) NOT NULL,
    summary         VARCHAR(512),
    description     TEXT,
    parameters      JSON NULL,             -- 语义为数组，默认 [] 由应用层写入
    responses       JSON NULL,             -- 语义为对象，默认 {} 由应用层写入
    errors          JSON NULL,             -- 语义为数组，默认 [] 由应用层写入
    examples        JSON NULL,             -- 语义为对象，默认 {} 由应用层写入
    updated_at      DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    PRIMARY KEY (id),
    KEY idx_api_path (method, path),
    KEY idx_api_system (system),
    CONSTRAINT fk_api_endpoints_document FOREIGN KEY (document_id) REFERENCES documents(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE sync_logs (
    id              BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    source_id       BIGINT UNSIGNED NOT NULL,
    status          VARCHAR(16) NOT NULL,  -- success / partial / failed
    success_cnt     INTEGER NOT NULL DEFAULT 0,
    fail_cnt        INTEGER NOT NULL DEFAULT 0,
    error_msg       TEXT,
    started_at      DATETIME(3) NOT NULL,
    finished_at     DATETIME(3),
    PRIMARY KEY (id),
    KEY idx_sync_source (source_id, started_at DESC),
    CONSTRAINT fk_sync_logs_source FOREIGN KEY (source_id) REFERENCES knowledge_sources(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- ===== 会话与消息 =====
CREATE TABLE sessions (
    id          BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    user_id     BIGINT UNSIGNED NOT NULL,
    title       VARCHAR(255),
    created_at  DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    updated_at  DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    PRIMARY KEY (id),
    KEY idx_sessions_user (user_id),
    CONSTRAINT fk_sessions_user FOREIGN KEY (user_id) REFERENCES users(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE messages (
    id          BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    session_id  BIGINT UNSIGNED NOT NULL,
    role        VARCHAR(16) NOT NULL,  -- user / assistant
    content     TEXT NOT NULL,
    created_at  DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    PRIMARY KEY (id),
    KEY idx_messages_session (session_id, created_at),
    CONSTRAINT fk_messages_session FOREIGN KEY (session_id) REFERENCES sessions(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE message_citations (
    id          BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    message_id  BIGINT UNSIGNED NOT NULL,
    chunk_id    BIGINT UNSIGNED NOT NULL,
    ref_no      INTEGER NOT NULL,
    PRIMARY KEY (id),
    KEY idx_citations_message (message_id),
    CONSTRAINT fk_citations_message FOREIGN KEY (message_id) REFERENCES messages(id) ON DELETE CASCADE,
    CONSTRAINT fk_citations_chunk FOREIGN KEY (chunk_id) REFERENCES chunks(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE retrieval_logs (
    id          BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    message_id  BIGINT UNSIGNED NOT NULL,
    query       TEXT NOT NULL,
    topk_ids    JSON NOT NULL,  -- 语义为 BIGINT 数组
    scores      JSON NOT NULL,  -- 语义为 REAL 数组
    latency_ms  INTEGER NOT NULL,
    created_at  DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    PRIMARY KEY (id),
    CONSTRAINT fk_retrieval_logs_message FOREIGN KEY (message_id) REFERENCES messages(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- ===== 联调与审计 =====
CREATE TABLE environments (
    id                  BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    name                VARCHAR(64) NOT NULL,
    base_url            VARCHAR(512) NOT NULL,
    credential_encrypted TEXT NOT NULL,    -- AES-GCM 密文 + nonce
    credential_nonce    VARCHAR(64) NOT NULL,
    allow_methods       JSON NULL,         -- 语义为数组，默认 ["GET"] 由应用层写入
    status              VARCHAR(16) NOT NULL DEFAULT 'active',
    created_at          DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    PRIMARY KEY (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE whitelist (
    id              BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    env_id          BIGINT UNSIGNED NOT NULL,
    domain          VARCHAR(255) NOT NULL,
    path_pattern    VARCHAR(512) NOT NULL DEFAULT '/',
    methods         JSON NULL,             -- 语义为数组，默认 ["GET"] 由应用层写入
    created_at      DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    PRIMARY KEY (id),
    KEY idx_whitelist_env (env_id),
    CONSTRAINT fk_whitelist_env FOREIGN KEY (env_id) REFERENCES environments(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE proxy_audits (
    id              BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    user_id         BIGINT UNSIGNED NOT NULL,
    env_id          BIGINT UNSIGNED NOT NULL,
    endpoint_id     BIGINT UNSIGNED,
    method          VARCHAR(8) NOT NULL,
    path            VARCHAR(512) NOT NULL,
    req_param_keys  JSON NULL,             -- 仅字段名，不含值；默认 [] 由应用层写入
    req_hash        VARCHAR(64),           -- 请求体 hash
    resp_status     INTEGER,
    latency_ms      INTEGER,
    created_at      DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    PRIMARY KEY (id),
    KEY idx_audit_user (user_id, created_at DESC),
    KEY idx_audit_env (env_id, created_at DESC),
    CONSTRAINT fk_audit_user FOREIGN KEY (user_id) REFERENCES users(id),
    CONSTRAINT fk_audit_env FOREIGN KEY (env_id) REFERENCES environments(id),
    CONSTRAINT fk_audit_endpoint FOREIGN KEY (endpoint_id) REFERENCES api_endpoints(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- ===== 反馈与未命中 =====
CREATE TABLE feedback (
    id          BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    message_id  BIGINT UNSIGNED NOT NULL,
    user_id     BIGINT UNSIGNED NOT NULL,
    type        VARCHAR(16) NOT NULL,  -- up / down / correction
    reason      VARCHAR(64),
    text        TEXT,
    created_at  DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    PRIMARY KEY (id),
    KEY idx_feedback_message (message_id),
    CONSTRAINT fk_feedback_message FOREIGN KEY (message_id) REFERENCES messages(id) ON DELETE CASCADE,
    CONSTRAINT fk_feedback_user FOREIGN KEY (user_id) REFERENCES users(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE unanswerable_pool (
    id                  BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    question            TEXT NOT NULL,
    message_id          BIGINT UNSIGNED,
    status              VARCHAR(16) NOT NULL DEFAULT 'pending', -- pending / handling / resolved
    handled_by          BIGINT UNSIGNED,
    resolved_source_id  BIGINT UNSIGNED,
    handled_at          DATETIME(3),
    created_at          DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    PRIMARY KEY (id),
    CONSTRAINT fk_unanswerable_message FOREIGN KEY (message_id) REFERENCES messages(id),
    CONSTRAINT fk_unanswerable_handler FOREIGN KEY (handled_by) REFERENCES users(id),
    CONSTRAINT fk_unanswerable_source FOREIGN KEY (resolved_source_id) REFERENCES knowledge_sources(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- ===== 统计日表 =====
CREATE TABLE stats_daily (
    id              BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    stat_date       DATE NOT NULL,
    qa_count        INTEGER NOT NULL DEFAULT 0,
    active_users    INTEGER NOT NULL DEFAULT 0,
    satisfaction    FLOAT,
    unanswerable_cnt INTEGER NOT NULL DEFAULT 0,
    invoke_count    INTEGER NOT NULL DEFAULT 0,
    invoke_success_rate FLOAT,
    created_at      DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    PRIMARY KEY (id),
    UNIQUE KEY uk_stats_daily_date (stat_date)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
```

---

## 6. 接口设计

### 6.0 通用约定

- 统一前缀：`/api/v1`
- 鉴权：除 `/auth/login` 外，所有接口需 `Authorization: Bearer <token>`
- 响应格式：`{ "code": 0, "msg": "ok", "data": ... }`，错误码见 6.7
- 分页：`?page=1&page_size=20`，响应 `{ "items": [...], "total": N }`

### 6.1 auth

#### POST `/api/v1/auth/login`

请求：
```json
{ "username": "alice", "password": "******" }
```
响应 `data`：
```json
{ "token": "eyJhbGci...", "user": { "id": 1, "username": "alice", "role": "admin" } }
```

#### GET `/api/v1/auth/me`

响应 `data`：当前用户信息。

### 6.2 chat

#### POST `/api/v1/chat/sessions`
新建会话。响应 `data`：`{ "id": 1, "title": "新会话" }`。

#### GET `/api/v1/chat/sessions`
当前用户会话列表（分页）。

#### GET `/api/v1/chat/sessions/{id}/messages`
历史消息列表。

#### POST `/api/v1/chat/sessions/{id}/messages:stream`
**SSE 流式提问**。请求：`{ "question": "..." }`。

响应 `Content-Type: text/event-stream`，事件：
- `data: {"token":"..."}` 逐 token
- `data: {"citations":[{"ref_no":1,"chunk_id":123,"title":"...","path":"..."}]}` 引用
- `data: {"done":true}` 结束
- `data: {"error":"..."}` 异常

#### DELETE `/api/v1/chat/sessions/{id}`
删除会话（仅本人或管理员）。

### 6.3 proxy

#### GET `/api/v1/proxy/endpoints?q=...&system=...&method=...&page=&page_size=`
接口检索。响应 `data.items`：接口摘要列表（id, system, method, path, summary）。

#### GET `/api/v1/proxy/endpoints/{id}`
接口详情。响应 `data`：完整 `api_endpoints` 记录。

#### GET `/api/v1/proxy/endpoints/by-chunk/{chunk_id}`
按切片反查接口详情，用于问答引用跳转。切片首行需为 `METHOD /path`。

#### POST `/api/v1/proxy/endpoints/{id}/examples`
请求：`{ "lang": "curl" }`（curl/postman/java/python）。响应 `data`：`{ "code": "..." }`。

#### GET `/api/v1/proxy/environments`
可用环境列表（不含凭证）。

#### POST `/api/v1/proxy/environments`、PUT `/api/v1/proxy/environments/{id}`、DELETE `/api/v1/proxy/environments/{id}`
环境 CRUD（管理员）。请求含 `name / base_url / credential / allow_methods / status`；`credential` 只写不读，响应仅返回 `credential_configured` 与 `credential_masked`。

#### GET/POST `/api/v1/proxy/environments/{id}/whitelist`、PUT/DELETE `/api/v1/proxy/whitelist/{rule_id}`
白名单规则维护（管理员）：`domain + path_pattern + methods`。

#### POST `/api/v1/proxy/endpoints/{id}/invoke`
试调用。请求：
```json
{
  "env_id": 1,
  "params": { "query": {...}, "body": {...}, "headers": {...} }
}
```
响应 `data`：
```json
{
  "status_code": 200,
  "latency_ms": 123,
  "headers": { "content-type": "application/json" },
  "body": "{...脱敏后...}",
  "audit_id": 99
}
```
错误：白名单不通过返回 403 + 错误码 `PROXY_WHITELIST_DENIED`。

#### GET `/api/v1/proxy/audits?user_id=&env_id=&page=&page_size=`
试调用审计（管理员）。

### 6.4 knowledge

#### GET/POST/PUT/DELETE `/api/v1/knowledge/sources`
知识源 CRUD（管理员）。`config` 字段按类型不同：
- github/gitee：`{ "repo": "org/repo", "branch": "main", "token": "***", "includes": ["docs/**"], "excludes": [] }`
- dir：`{ "base_path": "/data/docs" }`
- upload：`{}`

#### POST `/api/v1/knowledge/documents/upload`
`multipart/form-data`，字段 `file` + `source_id`。

#### POST `/api/v1/knowledge/sources/{id}/sync`
手动触发同步（管理员）。

#### GET `/api/v1/knowledge/sources/{id}/sync-logs`
同步日志列表。

#### GET `/api/v1/knowledge/chunks/{id}`
切片详情（用于引用查看）。

#### POST `/api/v1/knowledge/index/rebuild`
请求：`{ "source_id": 1 }`（可选，不传则全量）。管理员。

### 6.5 feedback

#### POST `/api/v1/feedback`
请求：`{ "message_id": 1, "type": "down", "reason": "inaccurate", "text": "..." }`。

#### GET `/api/v1/feedback/stats?start_date=&end_date=`
反馈统计（管理员）。响应 `data`：`{ total, by_type, by_reason, corrections }`。

#### GET `/api/v1/feedback/corrections?start_date=&end_date=&page=&page_size=`
纠错明细（管理员）。每条包含原问题、原答案（`needs_improvement=true`）、纠错原因、补充说明、反馈人与时间。

#### GET `/api/v1/feedback/unanswerable?status=&keyword=&page=&page_size=`
未命中池（管理员）。响应 `data`：`{ items, total, page, page_size }`，每条包含问题、状态、处理人、关联知识源、创建/处理时间。

#### PUT `/api/v1/feedback/unanswerable/{id}`
处理未命中（管理员）。请求：`{ "status": "resolved", "resolved_source_id": 2 }`；`status` 取 `pending/handling/resolved`，关联知识源不存在时返回 40401。

### 6.6 stats

#### POST `/api/v1/stats/aggregate?stat_date=2026-12-10`
手动聚合指定日期统计（管理员，不传默认昨天），用于回补与对账。

#### GET `/api/v1/stats/overview?start_date=&end_date=`
概览指标。

#### GET `/api/v1/metrics`
Prometheus 抓取端点，输出请求数、错误数、延迟汇总与存活标识，字段口径见 3.10。

#### GET `/api/v1/stats/unanswerable-top?limit=20`
未命中 TopN。

### 6.7 错误码

| HTTP | code | 说明 |
| --- | --- | --- |
| 400 | 40001 | 参数校验失败 |
| 401 | 40101 | 未登录或 token 无效 |
| 401 | 40102 | token 过期 |
| 403 | 40301 | 无权限（角色不足） |
| 403 | 40310 | PROXY_WHITELIST_DENIED 试调用被白名单拦截 |
| 403 | 40311 | PROXY_METHOD_NOT_ALLOWED 环境未放开该请求方法 |
| 404 | 40401 | 资源不存在 |
| 409 | 40901 | 资源冲突（如用户名重复） |
| 413 | 41301 | 文件过大 |
| 413 | 41302 | PROXY_RESPONSE_TOO_LARGE 试调用响应体超限 |
| 415 | 41501 | 不支持的文件类型 |
| 429 | 42901 | 限流 |
| 500 | 50001 | 服务内部错误 |
| 502 | 50201 | 模型服务不可用 |
| 502 | 50202 | PROXY_UPSTREAM_ERROR 试调用上游请求失败 |
| 504 | 50401 | 模型服务超时 |
| 504 | 50402 | PROXY_TIMEOUT 试调用超时 |

---

## 7. 安全设计

### 7.1 认证与授权
- 所有写操作与管理接口校验 `admin` 角色。
- 会话/消息仅本人或管理员可访问（行级权限在 Service 层校验 `user_id`）。

### 7.2 凭证安全
- 测试环境凭证 AES-256-GCM 加密，密钥 `ENCRYPTION_KEY` 仅通过环境变量注入。
- 凭证永不返回前端；审计日志不存请求明文。

### 7.3 数据脱敏
- 响应脱敏规则：正则（手机号 `1\d{10}`、身份证、邮箱）+ 字段名黑名单（`token`, `password`, `secret`, `access_key`, 手机号字段名等）。
- 日志脱敏：请求体与响应体在记录日志前统一脱敏。

### 7.4 上传安全
- 文件类型白名单：`.md .pdf .docx .xlsx .json .yaml .yml`。
- 单文件上限 20MB，单知识源总量可配置。
- 文件落盘后重命名为 uuid，原始文件名仅存数据库。

### 7.5 试调用安全
- 域名+环境+路径+方法四重白名单校验，服务端强校验。
- 写操作二次确认；环境可配置 `allow_methods`。
- 请求超时 30s，响应体上限 10MB，防止大包阻塞。

### 7.6 限流
- 按用户：问答 60 次/分钟，试调用 30 次/分钟。
- 全局：问答 200 次/分钟，试调用 100 次/分钟。
- 令牌桶实现，超限返回 429。

### 7.7 合规
- 生产模型走内网网关，数据不出内网；公有云仅限开发期使用（`llm.provider` 配置控制）。

---

## 8. 部署与配置

### 8.1 目录结构（后端）

```
app/
  main.py
  api/            # 路由层（auth/chat/proxy/knowledge/feedback/stats）
  core/           # config, security, crypto, logger, errors, ratelimit, desensitize
  models/         # SQLAlchemy 模型
  schemas/        # Pydantic 模型
  services/       # 业务逻辑（auth/chat/retrieval/ingestion/proxy/...）
  providers/      # LLMProvider 适配器
  tasks/          # APScheduler 任务
  repositories/   # 数据访问
frontend/         # Vue 3 工程
deploy/
  nginx.conf
  .env.example
```

### 8.2 关键配置项（`.env`）

| 变量 | 说明 | 默认 |
| --- | --- | --- |
| `DATABASE_URL` | MySQL 连接串，如 `mysql+aiomysql://user:pass@127.0.0.1:3306/dev_assistant` | - |
| `CHROMA_HOST` | Chroma 服务地址 | 127.0.0.1 |
| `CHROMA_PORT` | Chroma 服务端口 | 8001 |
| `CHROMA_COLLECTION` | 向量集合名 | kb_chunks |
| `CHROMA_PERSIST_PATH` | Chroma 数据目录（服务端持久化） | /data/dev-assistant/chroma |
| `JWT_SECRET` | JWT 签名密钥 | - |
| `ENCRYPTION_KEY` | 凭证加密密钥（32 字节） | - |
| `PROXY_TIMEOUT` | 试调用超时（秒） | 30 |
| `PROXY_MAX_RESPONSE_BYTES` | 试调用响应体上限（字节） | 10485760 |
| `LLM_PROVIDER` | openai_compatible / internal_custom / mock | mock |
| `LLM_BASE_URL` | 模型网关地址 | - |
| `LLM_API_KEY` | 模型 API Key | - |
| `LLM_CHAT_MODEL` | chat 模型名 | - |
| `LLM_EMBEDDING_MODEL` | embedding 模型名 | - |
| `FILE_STORAGE_PATH` | 上传文件目录 | /data/dev-assistant/files |
| `SYNC_CRON` | 同步 cron 表达式 | 0 2 * * * |
| `APP__DATABASE__POOL_SIZE` | 数据库连接池大小 | 10 |
| `APP__DATABASE__MAX_OVERFLOW` | 连接池溢出上限 | 20 |
| `APP__DATABASE__POOL_RECYCLE` | 连接回收秒数 | 1800 |
| `APP__RETRIEVAL__CANDIDATE_MULTIPLIER` | 候选召回放大倍数 | 3 |
| `APP__RETRIEVAL__RERANK_WEIGHT` | 重排分融合权重（0~1） | 0.3 |
| `APP__RETRIEVAL__THRESHOLD` / `__VECTOR_WEIGHT` / `__KEYWORD_WEIGHT` | 兜底阈值与融合权重 | 0.3 / 0.2 / 0.8 |
| `APP__RETRIEVAL__CACHE_TTL_SECONDS` | 查询向量缓存 TTL（0 关闭） | 60 |
| `APP__RETRIEVAL__CACHE_MAX_ENTRIES` | 查询向量缓存条目上限 | 512 |

### 8.3 部署步骤

1. 安装 MySQL 8.0+，在 `my.cnf` 的 `[mysqld]` 设置 `ngram_token_size=2` 并重启；创建数据库与账号，执行第 5.2 节 DDL（含 `FULLTEXT ... WITH PARSER ngram` 索引），写入种子管理员。
2. 安装并启动 Chroma 1.x（`pip install chromadb`），systemd 托管：`chroma run --host 127.0.0.1 --port 8001 --path /data/dev-assistant/chroma`；后端启动时初始化 collection `kb_chunks`（`hnsw:space=cosine`）。
3. 配置 `.env`（数据库、Chroma、模型网关、密钥）。
4. 后端：`pip install -r requirements.txt`，`uvicorn app.main:app --workers 4 --host 0.0.0.0 --port 8000`。
5. 前端：`npm run build`，产物由 Nginx 托管。
6. Nginx 配置：静态资源 `/`，API 反向代理 `/api` 到 8000，SSE 透传（关闭 proxy_buffering）。
7. systemd 管理两个单元：`dev-assistant-api`（后端）与 `dev-assistant-chroma`（Chroma），均开机自启。

---

## 9. 非功能实现对照

| NFR | 实现 |
| --- | --- |
| NFR-01 性能 | Chroma HNSW 向量检索 + MySQL ngram 全文检索 + SSE 流式、检索与生成分离；连接池进程内复用、查询向量 TTL 缓存、候选召回放大 |
| NFR-02 并发扩展 | 后端无状态多 worker、Nginx 负载均衡、摄入任务独立进程 |
| NFR-03 安全 | 见第 7 节 |
| NFR-04 可用性 | 模型降级返回检索结果、单知识源失败隔离、DB 连接池 |
| NFR-05 可观测 | 结构化 JSON 日志 + trace id、retrieval_logs/proxy_audits 审计表 |
| NFR-06 合规 | 生产强制内网网关、上传与日志脱敏、凭证最小权限 |
| NFR-07 可维护性 | 全配置驱动、Provider/Collector/VectorStore 可插拔 |

---

## 10. 需求追踪矩阵

| FR | 模块 | 接口 | 数据表 |
| --- | --- | --- | --- |
| FR-01 自然语言问答 | chat | POST /chat/sessions/{id}/messages:stream | sessions, messages |
| FR-02 引用溯源 | chat + retrieval | 同上 + GET /knowledge/chunks/{id} | message_citations, chunks |
| FR-03 多轮对话 | chat | POST/GET /chat/sessions, messages | sessions, messages |
| FR-04 无答案兜底 | chat | 流式接口 | - |
| FR-05 反馈纠错 | feedback | POST /feedback | feedback |
| FR-06 未命中沉淀 | feedback | GET/PUT /feedback/unanswerable | unanswerable_pool |
| FR-07 接口检索 | proxy | GET /proxy/endpoints | api_endpoints |
| FR-08 接口详情问答 | proxy | GET /proxy/endpoints/{id} | api_endpoints |
| FR-09 调用示例生成 | proxy | POST /proxy/endpoints/{id}/examples | api_endpoints |
| FR-10 测试环境试调用 | proxy | POST /proxy/endpoints/{id}/invoke | proxy_audits |
| FR-11 凭证统一管理 | proxy + settings | environments CRUD | environments |
| FR-12 白名单与审计 | proxy | invoke + GET /proxy/audits | whitelist, proxy_audits |
| FR-13 响应脱敏 | proxy | invoke | - |
| FR-14 知识源管理 | knowledge | /knowledge/sources | knowledge_sources |
| FR-15 文件上传 | knowledge | POST /knowledge/documents/upload | documents |
| FR-16 解析切分 | ingestion | - | chunks, api_endpoints |
| FR-17 定时增量同步 | ingestion | POST /knowledge/sources/{id}/sync | sync_logs |
| FR-18 索引管理 | knowledge | POST /knowledge/index/rebuild | chunks, documents |
| FR-19 知识源状态 | knowledge | GET /knowledge/sources/{id}/sync-logs | sync_logs |
| FR-20 内置账号登录 | auth | POST /auth/login | users |
| FR-21 角色权限 | auth | 全局依赖 | users |
| FR-22 使用统计 | stats | /stats/* | stats_daily |
| FR-23 监控接入预留 | common | 日志/指标输出 | - |

---

## 11. 扩展性设计（非本期，仅预留）

> 以下能力不在本期实现范围，仅在架构上预留扩展点，避免改动核心结构。

| 扩展能力 | 预留方式 |
| --- | --- |
| 新增模型提供方 | 实现 `LLMProvider` 接口，配置注册 |
| 新增知识源 | 实现 `Collector` 接口，配置注册 |
| 向量库可替换（当前 Chroma，可换 pgvector/Milvus） | 抽象 `VectorStore` 接口，当前 Chroma 单节点服务实现；替换 pgvector/Milvus 属非本期 |
| 向量与元数据双写对账任务 | 当前由补偿任务扫描 `index_failed` 文档与 Chroma 孤儿切片重试/清理，独立对账服务与告警属非本期 |
| SSO 接入 | auth 模块预留 OAuth2/OIDC 回调接口位 |
| 系统监控告警 | common.metrics 统一指标输出，独立服务消费 |
| 多租户隔离 | 业务表预留 `tenant_id` 字段（当前固定值） |
| 对象存储 MinIO | 文件存储抽象 `FileStorage` 接口（当前本地磁盘实现） |
| 异步任务 Celery+Redis | 摄入任务当前用 APScheduler，抽象 `TaskRunner` 接口 |
