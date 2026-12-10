from pathlib import Path

from sqlalchemy import delete
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.errors import BusinessException
from app.models.api_endpoint import ApiEndpoint
from app.models.chunk import Chunk
from app.models.document import Document
from app.services import parsers, swagger_parser, table_design_parser

STRUCTURED_TYPES = {"json", "yaml", "yml"}


def _build_chunks(
    document: Document, contents: list[str], settings: Settings, extra_meta: dict | None = None
) -> list[Chunk]:
    extra_meta = extra_meta or {}
    return [
        Chunk(
            document_id=document.id,
            chunk_index=index,
            content=content,
            source_type="upload",
            source_name=document.file_name,
            system_name=settings.name,
            meta={
                "source_id": document.source_id,
                "document_id": document.id,
                "doc_type": extra_meta.get("doc_type") or document.file_type,
                "system": settings.name,
                "file_name": document.file_name,
                "file_type": document.file_type,
                "chunk_index": index,
                **{k: v for k, v in extra_meta.items() if k != "doc_type"},
            },
            hit_count=0,
        )
        for index, content in enumerate(contents)
    ]


def _build_table_chunks(
    document: Document, tables: list[table_design_parser.TableDesign], settings: Settings
) -> list[Chunk]:
    return [
        Chunk(
            document_id=document.id,
            chunk_index=index,
            content=table_design_parser.render_table(table),
            source_type="upload",
            source_name=document.file_name,
            system_name=settings.name,
            meta={
                "source_id": document.source_id,
                "document_id": document.id,
                "doc_type": "table",
                "table_name": table.name,
                "field_count": len(table.fields),
                "system": settings.name,
                "file_name": document.file_name,
                "file_type": document.file_type,
                "chunk_index": index,
            },
            hit_count=0,
        )
        for index, table in enumerate(tables)
    ]


def _parse_swagger(document: Document, settings: Settings) -> tuple[list[Chunk], list[ApiEndpoint]]:
    spec = swagger_parser.load_spec(document.file_path, document.file_type)
    if not swagger_parser.is_swagger(spec):
        raise ValueError("文件不是有效的 Swagger/OpenAPI 文档")
    endpoints = swagger_parser.parse_endpoints(spec)
    if not endpoints:
        raise ValueError("Swagger 文档中未找到接口定义")

    contents: list[str] = []
    for endpoint in endpoints:
        contents.extend(parsers.chunk_plain_text(endpoint["text"], settings))

    chunks = _build_chunks(
        document,
        contents,
        settings,
        extra_meta={"doc_type": "swagger"},
    )
    records = [
        ApiEndpoint(
            document_id=document.id,
            system=endpoint["system"],
            method=endpoint["method"],
            path=endpoint["path"],
            summary=endpoint["summary"],
            description=endpoint["description"],
            parameters=endpoint["parameters"],
            responses=endpoint["responses"],
            errors=endpoint["errors"],
            examples=endpoint["examples"],
        )
        for endpoint in endpoints
    ]
    return chunks, records


def parse_document(db: Session, document_id: int, settings: Settings) -> Document:
    document = db.get(Document, document_id)
    if document is None:
        raise BusinessException("文档不存在", code=40401, status_code=404)

    file_path = Path(document.file_path)
    if not file_path.exists():
        document.status = "parse_failed"
        db.commit()
        raise BusinessException("源文件不存在", code=50001, status_code=500)

    try:
        endpoint_records: list[ApiEndpoint] = []
        is_swagger = document.file_type.lower() in STRUCTURED_TYPES
        if is_swagger and swagger_parser.is_swagger(
            swagger_parser.load_spec(document.file_path, document.file_type)
        ):
            chunks, endpoint_records = _parse_swagger(document, settings)
        else:
            text = parsers.extract_text(document.file_path, document.file_type)
            tables = table_design_parser.parse_tables(text)
            if tables:
                chunks = _build_table_chunks(document, tables, settings)
            else:
                chunk_contents = parsers.chunk_text(text, document.file_type, settings)
                chunks = _build_chunks(document, chunk_contents, settings)
    except Exception as exc:
        document.status = "parse_failed"
        db.commit()
        raise BusinessException(f"文档解析失败: {exc}", code=50001, status_code=500) from exc

    db.execute(delete(Chunk).where(Chunk.document_id == document.id))
    db.execute(delete(ApiEndpoint).where(ApiEndpoint.document_id == document.id))
    db.add_all(chunks)
    db.add_all(endpoint_records)
    document.status = "parsed"
    document.chunk_count = len(chunks)
    db.commit()
    db.refresh(document)
    return document
