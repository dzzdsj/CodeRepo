from typing import Annotated

from fastapi import APIRouter, Depends

from app.core.config import Settings, get_settings
from app.schemas.common import ApiResponse
from app.schemas.health import ChromaHealthData, HealthData

router = APIRouter()


@router.get("/health", response_model=ApiResponse[HealthData])
def health(
    settings: Annotated[Settings, Depends(get_settings)],
) -> ApiResponse[HealthData]:
    return ApiResponse(
        data=HealthData(service=settings.name, version=settings.version)
    )


@router.get("/health/chroma", response_model=ApiResponse[ChromaHealthData])
def chroma_health(
    settings: Annotated[Settings, Depends(get_settings)],
) -> ApiResponse[ChromaHealthData]:
    """向量服务连通性检查：memory 后端直接 ok，chroma 后端走心跳。"""
    backend = settings.vector_store.backend.lower()
    if backend == "memory":
        return ApiResponse(
            data=ChromaHealthData(
                status="ok", backend=backend, collection=settings.vector_store.collection
            )
        )

    from app.services.vector_store import ChromaVectorStore, get_vector_store

    try:
        store = get_vector_store(settings)
        if isinstance(store, ChromaVectorStore) and store.health_check():
            return ApiResponse(
                data=ChromaHealthData(
                    status="ok",
                    backend=backend,
                    mode=store.mode,
                    collection=settings.vector_store.collection,
                )
            )
        return ApiResponse(
            data=ChromaHealthData(
                status="error",
                backend=backend,
                collection=settings.vector_store.collection,
                detail="heartbeat failed",
            )
        )
    except Exception as exc:
        return ApiResponse(
            data=ChromaHealthData(
                status="error",
                backend=backend,
                collection=settings.vector_store.collection,
                detail=str(exc),
            )
        )
