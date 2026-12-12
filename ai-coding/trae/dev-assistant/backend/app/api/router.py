from fastapi import APIRouter

from app.api.v1.endpoints import (
    auth,
    chat,
    documents,
    feedback,
    health,
    indexing,
    ingestion,
    knowledge,
    metrics,
    proxy,
    reconciliation,
    stats,
    sync,
    upload,
)

api_router = APIRouter()
api_router.include_router(health.router, tags=["health"])
api_router.include_router(auth.router)
api_router.include_router(chat.router)
api_router.include_router(feedback.router)
api_router.include_router(knowledge.router)
api_router.include_router(documents.router)
api_router.include_router(upload.router)
api_router.include_router(ingestion.router)
api_router.include_router(indexing.router)
api_router.include_router(sync.router)
api_router.include_router(reconciliation.router)
api_router.include_router(proxy.router)
api_router.include_router(stats.router)
api_router.include_router(metrics.router)
