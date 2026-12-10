from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.deps import require_admin
from app.core.config import Settings, get_settings
from app.db.session import get_db
from app.schemas.common import ApiResponse
from app.schemas.document import (
    ApiEndpointListResponse,
    ApiEndpointResponse,
    ChunkListResponse,
    ChunkResponse,
    DocumentListResponse,
    DocumentResponse,
    RebuildResponse,
)
from app.services import document_service, index_rebuild_service

router = APIRouter(prefix="/knowledge", tags=["knowledge"])


def chunk_response(chunk) -> ChunkResponse:
    return ChunkResponse(
        id=chunk.id,
        document_id=chunk.document_id,
        chunk_index=chunk.chunk_index,
        content=chunk.content,
        source_type=chunk.source_type,
        source_name=chunk.source_name,
        system_name=chunk.system_name,
        metadata=chunk.meta,
        hit_count=chunk.hit_count,
        created_at=chunk.created_at,
        updated_at=chunk.updated_at,
    )


@router.get("/documents", response_model=ApiResponse[DocumentListResponse])
def list_documents(
    admin: Annotated[object, Depends(require_admin)],
    source_id: int | None = Query(default=None),
    status: str | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
) -> ApiResponse[DocumentListResponse]:
    items, total = document_service.list_documents(
        db, source_id=source_id, status=status, page=page, page_size=page_size
    )
    return ApiResponse(
        data=DocumentListResponse(
            items=[DocumentResponse.model_validate(item) for item in items],
            total=total,
            page=page,
            page_size=page_size,
        )
    )


@router.get("/documents/{document_id}", response_model=ApiResponse[DocumentResponse])
def get_document(
    document_id: int,
    admin: Annotated[object, Depends(require_admin)],
    db: Session = Depends(get_db),
) -> ApiResponse[DocumentResponse]:
    document = document_service.get_document(db, document_id)
    return ApiResponse(data=DocumentResponse.model_validate(document))


@router.get("/documents/{document_id}/chunks", response_model=ApiResponse[ChunkListResponse])
def list_document_chunks(
    document_id: int,
    admin: Annotated[object, Depends(require_admin)],
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
) -> ApiResponse[ChunkListResponse]:
    items, total = document_service.list_chunks(
        db, document_id=document_id, page=page, page_size=page_size
    )
    return ApiResponse(
        data=ChunkListResponse(
            items=[chunk_response(item) for item in items],
            total=total,
            page=page,
            page_size=page_size,
        )
    )


@router.get(
    "/documents/{document_id}/api-endpoints",
    response_model=ApiResponse[ApiEndpointListResponse],
)
def list_document_api_endpoints(
    document_id: int,
    admin: Annotated[object, Depends(require_admin)],
    db: Session = Depends(get_db),
) -> ApiResponse[ApiEndpointListResponse]:
    items, total = document_service.list_api_endpoints(db, document_id)
    return ApiResponse(
        data=ApiEndpointListResponse(
            items=[ApiEndpointResponse.model_validate(item) for item in items],
            total=total,
        )
    )


@router.get("/chunks/{chunk_id}", response_model=ApiResponse[ChunkResponse])
def get_chunk(
    chunk_id: int,
    admin: Annotated[object, Depends(require_admin)],
    db: Session = Depends(get_db),
) -> ApiResponse[ChunkResponse]:
    chunk = document_service.get_chunk(db, chunk_id)
    return ApiResponse(data=chunk_response(chunk))


@router.post("/sources/{source_id}/rebuild", response_model=ApiResponse[RebuildResponse])
def rebuild_source_index(
    source_id: int,
    admin: Annotated[object, Depends(require_admin)],
    settings: Settings = Depends(get_settings),
    db: Session = Depends(get_db),
) -> ApiResponse[RebuildResponse]:
    result = index_rebuild_service.rebuild_source_index(db, source_id, settings)
    return ApiResponse(
        data=RebuildResponse(
            source_id=result.source_id,
            rebuilt_cnt=result.rebuilt_cnt,
            skipped_cnt=result.skipped_cnt,
            fail_cnt=result.fail_cnt,
            error_msg=result.error_msg,
        )
    )


@router.post(
    "/documents/{document_id}/disable",
    response_model=ApiResponse[DocumentResponse],
)
def disable_document(
    document_id: int,
    admin: Annotated[object, Depends(require_admin)],
    settings: Settings = Depends(get_settings),
    db: Session = Depends(get_db),
) -> ApiResponse[DocumentResponse]:
    document = document_service.disable_document(db, document_id, settings)
    return ApiResponse(data=DocumentResponse.model_validate(document))


@router.post(
    "/documents/{document_id}/enable",
    response_model=ApiResponse[DocumentResponse],
)
def enable_document(
    document_id: int,
    admin: Annotated[object, Depends(require_admin)],
    settings: Settings = Depends(get_settings),
    db: Session = Depends(get_db),
) -> ApiResponse[DocumentResponse]:
    document = document_service.enable_document(db, document_id, settings)
    return ApiResponse(data=DocumentResponse.model_validate(document))


@router.delete("/documents/{document_id}", response_model=ApiResponse[None])
def delete_document(
    document_id: int,
    admin: Annotated[object, Depends(require_admin)],
    settings: Settings = Depends(get_settings),
    db: Session = Depends(get_db),
) -> ApiResponse[None]:
    document_service.delete_document(db, document_id, settings)
    return ApiResponse(data=None)
