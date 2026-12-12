# dev-assistant 部署指南

面向内网单机部署：MySQL 8 + Chroma + FastAPI 后端 + Nginx 托管前端。全程无需公网。

## 0. 目录约定

```
/opt/dev-assistant/
  backend/            # 后端代码（含 .venv）
  frontend/dist/      # 前端构建产物
  deploy/             # 本目录（.env / nginx.conf / *.service / mysql/）
/data/dev-assistant/
  chroma/             # Chroma 数据
  files/              # 上传文件
```

服务账号：`devassistant`（无登录权限的系统账号）。

```bash
sudo useradd -r -s /sbin/nologin devassistant || true
sudo mkdir -p /data/dev-assistant/chroma /data/dev-assistant/files
sudo chown -R devassistant:devassistant /data/dev-assistant
```

## 1. MySQL 8

1. 安装 MySQL 8.0+，在 `/etc/my.cnf` 的 `[mysqld]` 段添加并重启：

   ```ini
   [mysqld]
   ngram_token_size=2
   ```

   ```bash
   sudo systemctl restart mysqld
   # 验证
   mysql -u root -p -e "SHOW VARIABLES LIKE 'ngram_token_size';"   # 期望 2
   ```

2. 建库与表（含 `ft_chunks_content` ngram 全文索引）：

   ```bash
   mysql -u root -p < deploy/mysql/schema.sql
   ```

3. 创建应用账号并授权：

   ```sql
   CREATE USER 'dev'@'127.0.0.1' IDENTIFIED BY 'CHANGE_ME';
   GRANT ALL PRIVILEGES ON dev_assistant.* TO 'dev'@'127.0.0.1';
   FLUSH PRIVILEGES;
   ```

4. 写入种子管理员（二选一）：

   ```bash
   # 方式 A：独立脚本（bcrypt 哈希，幂等）
   cd backend && source .venv/bin/activate
   export ADMIN_USERNAME=admin ADMIN_PASSWORD='CHANGE_ME_strong'
   export DATABASE_URL='mysql+pymysql://dev:CHANGE_ME@127.0.0.1:3306/dev_assistant'
   python ../deploy/mysql/seed_admin.py

   # 方式 B：在 deploy/.env 配置 APP__INITIAL_ADMIN_USERNAME/PASSWORD，后端首次启动自动创建
   ```

   验证全文索引：`mysql -e "SHOW INDEX FROM dev_assistant.chunks WHERE Key_name='ft_chunks_content';"`

## 2. 后端

```bash
cd /opt/dev-assistant/backend
python3.11 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt   # 或 uv pip install -e .

cp ../deploy/.env.example ../deploy/.env
# 编辑 .env：数据库连接、SECRET_KEY、ENCRYPTION_KEY、模型网关、密钥等
```

`.env` 关键项见 [deploy/.env.example](.env.example) 注释。

## 3. Chroma

Chroma 已随后端依赖安装（`chromadb`）。由 systemd 托管 `chroma run`，见下方 unit。

## 4. 前端

```bash
cd frontend
npm ci
npm run build        # 产物在 frontend/dist
sudo mkdir -p /opt/dev-assistant/frontend
sudo cp -r dist /opt/dev-assistant/frontend/
```

## 5. systemd

```bash
sudo cp deploy/dev-assistant-api.service deploy/dev-assistant-chroma.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now dev-assistant-chroma
sudo systemctl enable --now dev-assistant-api

# 状态与健康检查
sudo systemctl status dev-assistant-api dev-assistant-chroma
curl http://127.0.0.1:8000/api/v1/health
curl http://127.0.0.1:8000/api/v1/health/chroma    # 期望 status=ok, mode=http
curl http://127.0.0.1:8001/api/v2/heartbeat        # chroma 直连
```

## 6. Nginx

```bash
sudo cp deploy/nginx.conf /etc/nginx/conf.d/dev-assistant.conf
sudo nginx -t && sudo systemctl reload nginx
```

要点：
- `/` → 前端 dist（SPA 回退到 index.html）。
- `/api/` → 后端 8000。
- SSE 路径（`:stream` / `:retry`）单独 location，`proxy_buffering off` + `add_header X-Accel-Buffering no`，保证逐 token 推送。
- `client_max_body_size 50m` 与上传上限一致。

## 7. 验收

浏览器访问 `http://<服务器IP>/`，用种子账号登录，依次验证：
1. 登录成功，进入主界面。
2. 知识库上传一个 Markdown → 同步 → 切片可见。
3. 问答页提问命中该文档 → 答案逐 token 流式输出且带引用。
4. `curl http://127.0.0.1:8000/metrics` 有指标输出。

## 8. 运维

```bash
# 日志
sudo journalctl -u dev-assistant-api -f          # JSON 结构化日志，含 trace_id
# 重启
sudo systemctl restart dev-assistant-api
# 手动触发统计聚合
curl -X POST "http://127.0.0.1:8000/api/v1/stats/aggregate?stat_date=$(date +%F)" \
  -H "Authorization: Bearer <admin_token>"
```

> 注：`trace_id` 由后端生成或透传 `X-Trace-Id`，nginx 已配置 `proxy_set_header X-Trace-Id $request_id`，可用同一 id 串联 nginx 访问日志与后端 JSON 日志。
