# 问答接口

## 会话
POST /api/v1/chat/sessions 新建会话，标题默认「新会话」，首次提问后按问题前 30 字自动生成标题，之后不再覆盖。

## 流式问答
POST /api/v1/chat/sessions/{id}/messages:stream 以 SSE 返回，事件包含 token、citations、degraded、done、error 五种类型。

## 多轮改写
有历史时先把追问改写为独立检索问句再检索；改写失败或超时则降级使用原问题。

## 重新生成
POST /api/v1/chat/messages/{id}:retry 用原问题重新生成回答并覆盖原消息；客户端停止生成时保留已输出片段并追加中断标记。
