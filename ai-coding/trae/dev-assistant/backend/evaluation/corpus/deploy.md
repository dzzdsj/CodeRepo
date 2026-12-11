# 部署说明

## 环境变量
生产环境通过环境变量覆盖配置，例如 APP__DATABASE_URL 指定 MySQL 连接串，APP__PROVIDER__CHAT_PROVIDER 切换模型适配器，无需改动业务代码。

## Nginx
SSE 接口需要在 Nginx 关闭 proxy_buffering，并设置 proxy_read_timeout 为 300 秒，避免流式回答被缓冲或超时断开。

## 进程管理
后端使用 systemd 托管 uvicorn 进程，前端静态资源由 Nginx 直接托管。

## 健康检查
GET /api/v1/health 返回 ok 表示服务正常，可接入负载均衡存活探测。
