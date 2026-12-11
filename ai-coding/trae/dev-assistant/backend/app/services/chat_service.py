import asyncio
import contextlib
import re
from collections.abc import AsyncIterator
from time import monotonic

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.models.chunk import Chunk
from app.models.document import Document
from app.models.message import Message
from app.models.message_citation import MessageCitation
from app.models.session import ChatSession
from app.models.user import User
from app.providers.factory import get_chat_provider
from app.services import context_service, retrieval_service, session_service

_CITATION_RE = re.compile(r"\[(\d+)\]")
DEGRADED_NOTICE = "模型服务暂不可用或响应超时，以下为知识库检索结果，未经过模型总结。"
REWRITE_PROMPT = (
    "你是一个检索问句改写器。请结合对话历史，把用户的最新问题改写成一个不依赖上下文、"
    "可独立用于知识库检索的完整问句，补全其中的指代（如“它”“这个接口”）与省略信息。"
    "只输出改写后的问句本身，不要解释、不要加引号。若最新问题本身已完整，则原样输出。"
)


def _list_history(db: Session, session_id: int, limit: int) -> list[dict]:
    rows = (
        db.execute(
            select(Message)
            .where(Message.session_id == session_id)
            .order_by(Message.created_at.desc(), Message.id.desc())
            .limit(limit)
        )
        .scalars()
        .all()
    )
    rows.reverse()
    return [{"role": row.role, "content": row.content} for row in rows]


def _save_message(db: Session, session_id: int, role: str, content: str) -> Message:
    message = Message(session_id=session_id, role=role, content=content)
    db.add(message)
    db.commit()
    db.refresh(message)
    return message


def _extract_citations(answer: str, citations) -> list:
    """从答案中正则提取 [n] 并映射到对应切片元信息。"""
    ref_map = {citation.ref_no: citation for citation in citations}
    found = []
    for ref_str in _CITATION_RE.findall(answer):
        ref_no = int(ref_str)
        if ref_no in ref_map and ref_no not in {item.ref_no for item in found}:
            found.append(ref_map[ref_no])
    return found


def load_message_citations(db: Session, message_ids: list[int]) -> dict[int, list[dict]]:
    """按消息批量加载引用来源（标题与路径），用于历史消息展示。"""
    if not message_ids:
        return {}
    rows = db.execute(
        select(MessageCitation, Chunk, Document)
        .join(Chunk, Chunk.id == MessageCitation.chunk_id)
        .join(Document, Document.id == Chunk.document_id)
        .where(MessageCitation.message_id.in_(message_ids))
        .order_by(MessageCitation.ref_no.asc())
    ).all()
    citations: dict[int, list[dict]] = {}
    for citation, _chunk, document in rows:
        citations.setdefault(citation.message_id, []).append(
            {
                "ref_no": citation.ref_no,
                "chunk_id": citation.chunk_id,
                "title": document.file_name,
                "path": document.file_path,
            }
        )
    return citations


def _build_chat_messages(system_prompt: str, question: str, history: list[dict]) -> list[dict]:
    messages = [{"role": "system", "content": system_prompt}]
    for row in history:
        messages.append({"role": row["role"], "content": row["content"]})
    messages.append({"role": "user", "content": question})
    return messages


async def rewrite_question(
    settings: Settings, question: str, history: list[dict]
) -> str:
    """基于最近历史把追问改写为独立检索问句；无历史或模型失败时降级用原问题。"""
    if not history:
        return question
    messages = [{"role": "system", "content": REWRITE_PROMPT}]
    messages.extend(history)
    messages.append({"role": "user", "content": f"最新问题：{question}"})
    try:
        provider = get_chat_provider(settings)
        rewritten = await asyncio.wait_for(
            provider.chat(messages, temperature=0.0),
            timeout=settings.provider.timeout,
        )
    except Exception:
        return question
    normalized = (rewritten or "").strip().strip('"').strip("“”").strip()
    return normalized or question


async def _stream_with_timeout(provider, messages: list[dict], timeout: float) -> AsyncIterator[str]:
    """逐 token 读取模型流，单次等待超过 timeout 视为模型不可用。"""
    iterator = provider.chat_stream(messages).__aiter__()
    try:
        while True:
            try:
                token = await asyncio.wait_for(anext(iterator), timeout=timeout)
            except StopAsyncIteration:
                break
            yield token
    finally:
        aclose = getattr(iterator, "aclose", None)
        if aclose is not None:
            with contextlib.suppress(Exception):
                await aclose()


async def stream_answer(
    db: Session,
    settings: Settings,
    chat_session: ChatSession,
    user: User,
    question: str,
) -> AsyncIterator[dict]:
    """执行问答主流程，按 SSE 事件 dict 形式 yield。"""
    question = (question or "").strip()
    session_service.update_title_from_question(db, chat_session, question)

    # 1. 加载历史并改写检索问句（失败降级用原问题）
    history = _list_history(db, chat_session.id, settings.chat.history_turns)
    search_question = await rewrite_question(settings, question, history)

    # 2. 检索
    started = monotonic()
    outcome = retrieval_service.retrieve(db, settings, search_question)
    latency_ms = int((monotonic() - started) * 1000)

    # 3. 先持久化用户消息
    user_message = _save_message(db, chat_session.id, "user", question)

    # 4. 兜底：检索无可靠结果
    if outcome.fallback:
        answer = outcome.message
        if outcome.related:
            related_lines = [
                f"- [{index}] {hit.content}"
                for index, hit in enumerate(outcome.related, start=1)
            ]
            answer = f"{outcome.message}\n" + "\n".join(related_lines)
        assistant_message = _save_message(db, chat_session.id, "assistant", answer)
        for index, hit in enumerate(outcome.related, start=1):
            db.add(
                MessageCitation(
                    message_id=assistant_message.id,
                    chunk_id=hit.chunk_id,
                    ref_no=index,
                )
            )
        db.commit()
        yield {"token": answer}
        yield {"done": True, "latency_ms": latency_ms}
        return

    # 5. 上下文组装
    assembly = context_service.assemble_context(
        outcome.hits, settings.chat.max_context_tokens
    )
    prompt = context_service.build_prompt(question, assembly.context)

    # 6. 拼接历史（history 已在改写前加载，不含当前问题）
    messages = _build_chat_messages(context_service.SYSTEM_PROMPT, question, history)

    # 7. 流式生成；模型异常或超时降级为检索结果
    full_answer = ""
    try:
        provider = get_chat_provider(settings)
        async for token in _stream_with_timeout(provider, messages, settings.provider.timeout):
            full_answer += token
            yield {"token": token}
    except Exception:
        full_answer = DEGRADED_NOTICE + "\n\n" + "\n".join(
            f"- [{index}] {hit.content}" for index, hit in enumerate(outcome.hits, start=1)
        )
        yield {"degraded": True, "message": DEGRADED_NOTICE, "replace": True}
        yield {"token": full_answer}

    # 8. 引用回填
    citation_items = _extract_citations(full_answer, assembly.citations)

    # 9. 保存助手消息
    assistant_message = _save_message(db, chat_session.id, "assistant", full_answer)
    for item in citation_items:
        db.add(
            MessageCitation(
                message_id=assistant_message.id,
                chunk_id=item.chunk_id,
                ref_no=item.ref_no,
            )
        )
    db.commit()

    citations_payload = [
        {
            "ref_no": item.ref_no,
            "chunk_id": item.chunk_id,
            "title": item.title,
            "path": item.path,
        }
        for item in citation_items
    ]
    yield {"citations": citations_payload}
    yield {"done": True, "latency_ms": latency_ms}
