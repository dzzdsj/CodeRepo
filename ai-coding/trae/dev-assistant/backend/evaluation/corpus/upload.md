# 文档上传

## 上传接口
调用 POST /api/v1/knowledge/upload，使用 multipart/form-data 上传，文件字段名为 file。允许的扩展名包括 .md、.txt、.pdf、.docx、.xlsx、.json、.yaml。

## 校验规则
非法扩展名返回 41501，超过 50MB 返回 41301。校验通过后文件以 uuid 重命名落盘，并在 documents 表记录文件名、路径、大小与状态。

## 关联知识源
上传时可以指定 source_id 把文档归属到某个知识源；未指定时文档只与上传记录关联，不会参与定时同步。
