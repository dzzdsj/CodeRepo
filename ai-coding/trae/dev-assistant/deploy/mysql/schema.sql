-- ============================================================================
-- dev-assistant MySQL 8 初始化脚本
-- 说明：本 DDL 与 backend/app/models 下的 SQLAlchemy 模型严格对齐。
-- 前置：在 my.cnf 的 [mysqld] 段设置 ngram_token_size=2 并重启 mysqld。
-- 使用：mysql -u root -p < schema.sql
-- ============================================================================

CREATE DATABASE IF NOT EXISTS dev_assistant
  DEFAULT CHARACTER SET utf8mb4
  COLLATE utf8mb4_0900_ai_ci;

USE dev_assistant;

-- ===== 账号 =====
CREATE TABLE IF NOT EXISTS users (
    id            INT UNSIGNED NOT NULL AUTO_INCREMENT,
    username      VARCHAR(64) NOT NULL,
    password_hash VARCHAR(255) NOT NULL,
    role          VARCHAR(16) NOT NULL DEFAULT 'user',
    status        VARCHAR(16) NOT NULL DEFAULT 'active',
    created_at    DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    updated_at    DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3)
                              ON UPDATE CURRENT_TIMESTAMP(3),
    PRIMARY KEY (id),
    UNIQUE KEY uk_users_username (username)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- ===== 知识源 =====
CREATE TABLE IF NOT EXISTS knowledge_sources (
    id          INT UNSIGNED NOT NULL AUTO_INCREMENT,
    name        VARCHAR(128) NOT NULL,
    source_type VARCHAR(16) NOT NULL,
    config      JSON NOT NULL,
    status      VARCHAR(16) NOT NULL DEFAULT 'active',
    created_by  INT UNSIGNED NULL,
    created_at  DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    updated_at  DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3)
                            ON UPDATE CURRENT_TIMESTAMP(3),
    PRIMARY KEY (id),
    UNIQUE KEY uk_knowledge_sources_name (name),
    KEY idx_knowledge_sources_type (source_type)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- ===== 文档 =====
CREATE TABLE IF NOT EXISTS documents (
    id           INT UNSIGNED NOT NULL AUTO_INCREMENT,
    source_id    INT UNSIGNED NULL,
    file_name    VARCHAR(255) NOT NULL,
    file_path    VARCHAR(1024) NOT NULL,
    file_type    VARCHAR(32) NOT NULL,
    content_hash VARCHAR(128) NOT NULL,
    status       VARCHAR(32) NOT NULL DEFAULT 'pending',
    chunk_count  INT NOT NULL DEFAULT 0,
    created_at   DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    updated_at   DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3)
                             ON UPDATE CURRENT_TIMESTAMP(3),
    PRIMARY KEY (id),
    KEY idx_documents_source (source_id),
    KEY idx_documents_file_name (file_name),
    KEY idx_documents_content_hash (content_hash),
    KEY idx_documents_status (status)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- ===== 切片（含 ngram 全文索引，支撑混合检索的关键词通道）=====
CREATE TABLE IF NOT EXISTS chunks (
    id          INT UNSIGNED NOT NULL AUTO_INCREMENT,
    document_id INT UNSIGNED NOT NULL,
    chunk_index INT NOT NULL,
    content     TEXT NOT NULL,
    source_type VARCHAR(32) NULL,
    source_name VARCHAR(255) NULL,
    system_name VARCHAR(255) NULL,
    metadata    JSON NOT NULL,
    hit_count   INT NOT NULL DEFAULT 0,
    created_at  DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    updated_at  DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3)
                            ON UPDATE CURRENT_TIMESTAMP(3),
    PRIMARY KEY (id),
    KEY idx_chunks_document (document_id),
    KEY idx_chunks_hit_count (hit_count),
    FULLTEXT KEY ft_chunks_content (content) WITH PARSER ngram
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- ===== 接口结构化记录 =====
CREATE TABLE IF NOT EXISTS api_endpoints (
    id          INT UNSIGNED NOT NULL AUTO_INCREMENT,
    document_id INT UNSIGNED NOT NULL,
    system      VARCHAR(128) NULL,
    method      VARCHAR(8) NOT NULL,
    path        VARCHAR(512) NOT NULL,
    summary     VARCHAR(512) NULL,
    description TEXT NULL,
    parameters  JSON NOT NULL,
    responses   JSON NOT NULL,
    errors      JSON NOT NULL,
    examples    JSON NOT NULL,
    updated_at  DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3)
                            ON UPDATE CURRENT_TIMESTAMP(3),
    PRIMARY KEY (id),
    KEY idx_api_document (document_id),
    KEY idx_api_system (system),
    KEY idx_api_method (method),
    KEY idx_api_path (path)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- ===== 同步日志 =====
CREATE TABLE IF NOT EXISTS sync_logs (
    id          INT UNSIGNED NOT NULL AUTO_INCREMENT,
    source_id   INT UNSIGNED NOT NULL,
    status      VARCHAR(16) NOT NULL,
    success_cnt INT NOT NULL DEFAULT 0,
    fail_cnt    INT NOT NULL DEFAULT 0,
    skipped_cnt INT NOT NULL DEFAULT 0,
    error_msg   TEXT NULL,
    started_at  DATETIME(3) NOT NULL,
    finished_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    PRIMARY KEY (id),
    KEY idx_sync_logs_source (source_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- ===== 会话 =====
CREATE TABLE IF NOT EXISTS sessions (
    id         INT UNSIGNED NOT NULL AUTO_INCREMENT,
    user_id    INT UNSIGNED NOT NULL,
    title      VARCHAR(255) NULL,
    created_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    updated_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3)
                           ON UPDATE CURRENT_TIMESTAMP(3),
    PRIMARY KEY (id),
    KEY idx_sessions_user (user_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- ===== 消息 =====
CREATE TABLE IF NOT EXISTS messages (
    id         INT UNSIGNED NOT NULL AUTO_INCREMENT,
    session_id INT UNSIGNED NOT NULL,
    role       VARCHAR(16) NOT NULL,
    content    TEXT NOT NULL,
    created_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    PRIMARY KEY (id),
    KEY idx_messages_session (session_id, created_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- ===== 消息引用 =====
CREATE TABLE IF NOT EXISTS message_citations (
    id         INT UNSIGNED NOT NULL AUTO_INCREMENT,
    message_id INT UNSIGNED NOT NULL,
    chunk_id   INT UNSIGNED NOT NULL,
    ref_no     INT NOT NULL,
    PRIMARY KEY (id),
    KEY idx_citations_message (message_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- ===== 联调环境 =====
CREATE TABLE IF NOT EXISTS environments (
    id                   INT UNSIGNED NOT NULL AUTO_INCREMENT,
    name                 VARCHAR(64) NOT NULL,
    base_url             VARCHAR(512) NOT NULL,
    credential_encrypted TEXT NOT NULL,
    credential_nonce     VARCHAR(64) NOT NULL,
    allow_methods        JSON NOT NULL,
    status               VARCHAR(16) NOT NULL DEFAULT 'active',
    created_at           DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    PRIMARY KEY (id),
    UNIQUE KEY uk_environments_name (name)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- ===== 白名单 =====
CREATE TABLE IF NOT EXISTS whitelist (
    id           INT UNSIGNED NOT NULL AUTO_INCREMENT,
    env_id       INT UNSIGNED NOT NULL,
    domain       VARCHAR(255) NOT NULL,
    path_pattern VARCHAR(512) NOT NULL DEFAULT '/',
    methods      JSON NOT NULL,
    created_at   DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    PRIMARY KEY (id),
    KEY idx_whitelist_env (env_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- ===== 试调用审计 =====
CREATE TABLE IF NOT EXISTS proxy_audits (
    id             INT UNSIGNED NOT NULL AUTO_INCREMENT,
    user_id        INT UNSIGNED NOT NULL,
    env_id         INT UNSIGNED NOT NULL,
    endpoint_id    INT UNSIGNED NULL,
    method         VARCHAR(8) NOT NULL,
    path           VARCHAR(512) NOT NULL,
    req_param_keys JSON NOT NULL,
    req_hash       VARCHAR(64) NULL,
    resp_status    INT NULL,
    latency_ms     INT NULL,
    created_at     DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    PRIMARY KEY (id),
    KEY idx_audit_user (user_id),
    KEY idx_audit_env (env_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- ===== 反馈 =====
CREATE TABLE IF NOT EXISTS feedback (
    id         INT UNSIGNED NOT NULL AUTO_INCREMENT,
    message_id INT UNSIGNED NOT NULL,
    user_id    INT UNSIGNED NOT NULL,
    type       VARCHAR(16) NOT NULL,
    reason     VARCHAR(64) NULL,
    text       TEXT NULL,
    created_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    PRIMARY KEY (id),
    KEY idx_feedback_message (message_id),
    KEY idx_feedback_user (user_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- ===== 未命中池 =====
CREATE TABLE IF NOT EXISTS unanswerable_pool (
    id                 INT UNSIGNED NOT NULL AUTO_INCREMENT,
    question           TEXT NOT NULL,
    message_id         INT UNSIGNED NULL,
    status             VARCHAR(16) NOT NULL DEFAULT 'pending',
    handled_by         INT UNSIGNED NULL,
    resolved_source_id INT UNSIGNED NULL,
    handled_at         DATETIME(3) NULL,
    created_at         DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    PRIMARY KEY (id),
    KEY idx_unanswerable_message (message_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- ===== 统计日表 =====
CREATE TABLE IF NOT EXISTS stats_daily (
    id                  INT UNSIGNED NOT NULL AUTO_INCREMENT,
    stat_date           DATE NOT NULL,
    qa_count            INT NOT NULL DEFAULT 0,
    active_users        INT NOT NULL DEFAULT 0,
    satisfaction        FLOAT NULL,
    unanswerable_cnt    INT NOT NULL DEFAULT 0,
    invoke_count        INT NOT NULL DEFAULT 0,
    invoke_success_rate FLOAT NULL,
    created_at          DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    PRIMARY KEY (id),
    UNIQUE KEY uk_stats_daily_date (stat_date)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
