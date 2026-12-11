# 文档解析

## Markdown 解析
Markdown 按标题层级切分，标题路径会写入切片内容前缀，例如「账号与鉴权 > 登录接口」，便于回答时保留结构。

## PDF 与 Word
PDF 使用 pdfminer 提取文本，Word 使用 python-docx 读取段落。解析结果为空时文档状态标记为 parse_failed。

## Excel 解析
Excel 按 sheet 切分，保留表头作为字段说明，每个 sheet 至少生成一个切片。

## 解析失败处理
源文件不存在或解析异常时，documents.status 置为 parse_failed 并记录错误信息，不影响同一批次中的其他文档。
