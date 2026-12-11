from app.services.context_service import (
    SYSTEM_PROMPT,
    assemble_context,
    build_prompt,
    estimate_tokens,
)
from app.services.retrieval_service import RetrievalHit


def make_hit(chunk_id: int, content: str, file_name: str = "doc.md") -> RetrievalHit:
    return RetrievalHit(
        chunk_id=chunk_id,
        document_id=1,
        chunk_index=0,
        content=content,
        score=0.9,
        vector_score=0.9,
        keyword_score=0.0,
        source_type="upload",
        source_name=file_name,
        system_name="dev-assistant",
        file_name=file_name,
        file_path=f"/tmp/{file_name}",
    )


def test_estimate_tokens():
    assert estimate_tokens("") == 0
    assert estimate_tokens("测试") == 2
    assert estimate_tokens("abcd") == 1
    assert estimate_tokens("a中") == 2


def test_assemble_context_keeps_all_hits_when_within_limit():
    hits = [make_hit(1, "登录接口说明", "auth.md"), make_hit(2, "订单接口说明", "order.md")]

    assembly = assemble_context(hits, max_tokens=100)

    assert assembly.context == "[1] 登录接口说明\n\n[2] 订单接口说明"
    assert [citation.ref_no for citation in assembly.citations] == [1, 2]
    assert assembly.citations[0].chunk_id == 1
    assert assembly.citations[1].title == "order.md"
    assert assembly.citations[1].path == "/tmp/order.md"


def test_assemble_context_stops_when_limit_reached():
    hits = [make_hit(1, "短"), make_hit(2, "很长的内容" * 20)]

    assembly = assemble_context(hits, max_tokens=5)

    assert len(assembly.citations) == 1
    assert assembly.context == "[1] 短"


def test_assemble_context_truncates_first_oversized_hit():
    hits = [make_hit(1, "很长的内容" * 50)]

    assembly = assemble_context(hits, max_tokens=5)

    assert assembly.context
    assert estimate_tokens(assembly.context) <= 5
    assert len(assembly.citations) == 1


def test_assemble_context_with_zero_limit_returns_empty():
    assembly = assemble_context([make_hit(1, "内容")], max_tokens=0)

    assert assembly.context == ""
    assert assembly.citations == []


def test_build_prompt_contains_instruction_question_and_context():
    prompt = build_prompt("登录接口怎么调用？", "[1] 登录接口说明")

    assert SYSTEM_PROMPT in prompt
    assert "仅依据" in prompt
    assert "登录接口怎么调用？" in prompt
    assert "[1] 登录接口说明" in prompt


def test_assemble_context_with_empty_hits():
    assembly = assemble_context([], max_tokens=100)

    assert assembly.context == ""
    assert assembly.citations == []
