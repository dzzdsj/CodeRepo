import asyncio
import contextlib
import logging
import re
from collections.abc import AsyncIterator
from time import monotonic

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.errors import BusinessException
from app.models.chunk import Chunk
from app.models.document import Document
from app.models.message import Message
from app.models.message_citation import MessageCitation
from app.models.session import ChatSession
from app.models.user import User
from app.providers.factory import get_chat_provider
from app.services import (
    context_service,
    retrieval_service,
    session_service,
    unanswerable_service,
)

logger = logging.getLogger(__name__)

_CITATION_RE = re.compile(r"\[(\d+)\]")
DEGRADED_NOTICE = "模型服务暂不可用或响应超时，以下为知识库检索结果，未经过模型总结。"
INTERRUPTED_SUFFIX = "\n\n（回答已中断，可点击重新生成）"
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


def _persist_answer(
    db: Session,
    session_id: int,
    answer: str,
    target: Message | None,
    citations: list[tuple[int, int]],
) -> Message:
    """保存或覆盖助手消息并重建引用关系，citations 为 (ref_no, chunk_id) 列表。"""
    if target is None:
        message = Message(session_id=session_id, role="assistant", content=answer)
        db.add(message)
        db.flush()
    else:
        message = target
        message.content = answer
        db.execute(delete(MessageCitation).where(MessageCitation.message_id == message.id))
    for ref_no, chunk_id in citations:
        db.add(MessageCitation(message_id=message.id, chunk_id=chunk_id, ref_no=ref_no))
    db.commit()
    db.refresh(message)
    return message


async def _answer_stream(
    db: Session,
    settings: Settings,
    session_id: int,
    question: str,
    search_question: str,
    history: list[dict],
    target: Message | None,
) -> AsyncIterator[dict]:
    """检索 → 生成 → 引用回填 → 落库；target 非空表示覆盖既有助手消息（重新生成）。"""
    started = monotonic()
    outcome = retrieval_service.retrieve(db, settings, search_question)
    latency_ms = int((monotonic() - started) * 1000)

    # 兜底：检索无可靠结果
    if outcome.fallback:
        answer = outcome.message
        if outcome.related:
            related_lines = [
                f"- [{index}] {hit.content}"
                for index, hit in enumerate(outcome.related, start=1)
            ]
            answer = f"{outcome.message}\n" + "\n".join(related_lines)
        saved = _persist_answer(
            db,
            session_id,
            answer,
            target,
            [
                (index, hit.chunk_id)
                for index, hit in enumerate(outcome.related, start=1)
            ],
        )
        # 未命中自动入池，失败不影响问答主流程
        try:
            unanswerable_service.record(db, question, saved.id)
        except Exception:
            logger.exception("未命中问题入池失败")
        yield {"token": answer}
        yield {"done": True, "latency_ms": latency_ms}
        return

    # 上下文组装：检索上下文进入本轮 user 内容，历史消息只保留原始问答
    assembly = context_service.assemble_context(
        outcome.hits, settings.chat.max_context_tokens
    )
    prompt = context_service.build_prompt(question, assembly.context)
    messages = _build_chat_messages(context_service.SYSTEM_PROMPT, prompt, history)

    # 流式生成；模型异常或超时降级为检索结果
    full_answer = ""
    provider = get_chat_provider(settings)
    stream = _stream_with_timeout(provider, messages, settings.provider.timeout)
    try:
        async for token in stream:
            full_answer += token
            yield {"token": token}
    except (asyncio.CancelledError, GeneratorExit):
        # 客户端停止生成：保留已输出片段，保证刷新后与后续追问的历史完整
        if full_answer:
            with contextlib.suppress(Exception):
                _persist_answer(
                    db,
                    session_id,
                    full_answer.rstrip() + INTERRUPTED_SUFFIX,
                    target,
                    [
                        (item.ref_no, item.chunk_id)
                        for item in _extract_citations(full_answer, assembly.citations)
                    ],
                )
        raise
    except Exception:
        full_answer = DEGRADED_NOTICE + "\n\n" + "\n".join(
            f"- [{index}] {hit.content}" for index, hit in enumerate(outcome.hits, start=1)
        )
        yield {"degraded": True, "message": DEGRADED_NOTICE, "replace": True}
        yield {"token": full_answer}
    finally:
        with contextlib.suppress(Exception):
            await stream.aclose()

    # 引用回填并落库
    citation_items = _extract_citations(full_answer, assembly.citations)
    _persist_answer(
        db,
        session_id,
        full_answer,
        target,
        [(item.ref_no, item.chunk_id) for item in citation_items],
    )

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

    # 2. 先持久化用户消息，再进入生成
    _save_message(db, chat_session.id, "user", question)

    inner = _answer_stream(
        db, settings, chat_session.id, question, search_question, history, None
    )
    try:
        async for event in inner:
            yield event
    finally:
        # 客户端中断时确保内层生成器被关闭，从而落库已输出的片段
        with contextlib.suppress(Exception):
            await inner.aclose()


def get_retry_message(db: Session, message_id: int, user: User) -> Message:
    """校验重新生成的目标：必须存在、属于当前用户会话、且为助手消息。"""
    message = db.get(Message, message_id)
    if message is None:
        raise BusinessException("消息不存在", code=40401, status_code=404)
    session_service.get_session_for_user(db, message.session_id, user)
    if message.role != "assistant":
        raise BusinessException("仅可重新生成助手回答", code=40002, status_code=400)
    return message


def retry_history(
    db: Session, session_id: int, message: Message, limit: int
) -> tuple[str, list[dict]]:
    """定位被重试回答对应的问题，并截取其之前的最近历史。"""
    rows = (
        db.execute(
            select(Message)
            .where(Message.session_id == session_id)
            .order_by(Message.created_at.asc(), Message.id.asc())
        )
        .scalars()
        .all()
    )
    index = next((i for i, row in enumerate(rows) if row.id == message.id), None)
    question_index = None
    if index is not None:
        for i in range(index - 1, -1, -1):
            if rows[i].role == "user":
                question_index = i
                break
    if question_index is None:
        raise BusinessException("未找到可重试的问题", code=40002, status_code=400)
    history = [
        {"role": row.role, "content": row.content}
        for row in rows[:question_index][-limit:]
    ]
    return rows[question_index].content, history


async def retry_answer(
    db: Session, settings: Settings, chat_session: ChatSession, message: Message
) -> AsyncIterator[dict]:
    """用原问题重新生成回答并覆盖原助手消息。"""
    question, history = retry_history(
        db, chat_session.id, message, settings.chat.history_turns
    )
    search_question = await rewrite_question(settings, question, history)
    inner = _answer_stream(
        db, settings, chat_session.id, question, search_question, history, message
    )
    try:
        async for event in inner:
            yield event
    finally:
        with contextlib.suppress(Exception):
            await inner.aclose()
