import math
from dataclasses import dataclass, field

from app.services.retrieval_service import RetrievalHit

SYSTEM_PROMPT = (
    "你是企业内部研发助手。请严格仅依据下方资料上下文回答用户问题，"
    "不得编造上下文中不存在的信息；回答中的引用使用 [n] 标注，"
    "编号必须与上下文中的编号一致。若上下文不足以回答，请直接说明无法从资料中找到答案。"
)


@dataclass
class Citation:
    ref_no: int
    chunk_id: int
    document_id: int
    title: str | None
    path: str | None


@dataclass
class ContextAssembly:
    context: str
    citations: list[Citation] = field(default_factory=list)


def _char_weight(char: str) -> float:
    return 1.0 if "\u4e00" <= char <= "\u9fff" else 0.25


def estimate_tokens(text: str) -> int:
    """粗略估算 token 数：中文按字计，其他字符按 4 字符 1 token 计。"""
    if not text:
        return 0
    return math.ceil(sum(_char_weight(char) for char in text))


def _truncate_to_tokens(text: str, max_tokens: int) -> str:
    used = 0.0
    for index, char in enumerate(text):
        weight = _char_weight(char)
        if used + weight > max_tokens:
            return text[:index]
        used += weight
    return text


def assemble_context(hits: list[RetrievalHit], max_tokens: int) -> ContextAssembly:
    """按检索顺序拼接 `[n]` 上下文，超出 token 上限时停止追加或截断首条。"""
    if max_tokens <= 0:
        return ContextAssembly(context="")

    parts: list[str] = []
    citations: list[Citation] = []
    used = 0

    for ref_no, hit in enumerate(hits, start=1):
        block = f"[{ref_no}] {hit.content}"
        block_tokens = estimate_tokens(block)
        remaining = max_tokens - used
        if block_tokens > remaining:
            if not parts and remaining > 0:
                truncated = _truncate_to_tokens(block, remaining).rstrip()
                if truncated:
                    parts.append(truncated)
                    citations.append(
                        Citation(
                            ref_no=ref_no,
                            chunk_id=hit.chunk_id,
                            document_id=hit.document_id,
                            title=hit.file_name or hit.source_name,
                            path=hit.file_path,
                        )
                    )
            break
        parts.append(block)
        citations.append(
            Citation(
                ref_no=ref_no,
                chunk_id=hit.chunk_id,
                document_id=hit.document_id,
                title=hit.file_name or hit.source_name,
                path=hit.file_path,
            )
        )
        used += block_tokens

    return ContextAssembly(context="\n\n".join(parts), citations=citations)


def build_prompt(question: str, context: str) -> str:
    return (
        f"{SYSTEM_PROMPT}\n\n"
        f"资料上下文：\n{context}\n\n"
        f"用户问题：{question}\n"
        "回答："
    )
