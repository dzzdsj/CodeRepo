from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.deps import CurrentUser, require_admin
from app.core.config import Settings, get_settings
from app.core.errors import BusinessException
from app.db.session import get_db
from app.models.document import Document
from app.models.environment import Environment
from app.models.whitelist import WhitelistRule
from app.schemas.common import ApiResponse
from app.schemas.proxy import (
    AuditListResponse,
    AuditResponse,
    EndpointDetailResponse,
    EndpointSearchResponse,
    EndpointSummary,
    EnvironmentCreate,
    EnvironmentResponse,
    EnvironmentUpdate,
    ExampleRequest,
    ExampleResponse,
    InvokeRequest,
    InvokeResponse,
    WhitelistCreate,
    WhitelistResponse,
    WhitelistUpdate,
)
from app.services import (
    endpoint_search_service,
    environment_service,
    example_generator,
    proxy_service,
    whitelist_service,
)

router = APIRouter(prefix="/proxy", tags=["proxy"])


def environment_response(environment: Environment) -> EnvironmentResponse:
    return EnvironmentResponse(**environment_service.to_payload(environment))


def whitelist_response(rule: WhitelistRule) -> WhitelistResponse:
    return WhitelistResponse(
        id=rule.id,
        env_id=rule.env_id,
        domain=rule.domain,
        path_pattern=rule.path_pattern,
        methods=[str(method).upper() for method in (rule.methods or [])],
    )


@router.get("/endpoints", response_model=ApiResponse[EndpointSearchResponse])
def search_endpoints(
    current_user: CurrentUser,
    q: str | None = Query(default=None),
    system: str | None = Query(default=None),
    method: str | None = Query(default=None),
    path: str | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[EndpointSearchResponse]:
    scored, total = endpoint_search_service.search(
        db,
        settings,
        q,
        system=system,
        method=method,
        path=path,
        page=page,
        page_size=page_size,
    )
    items = [
        EndpointSummary(
            id=endpoint.id,
            document_id=endpoint.document_id,
            system=endpoint.system,
            method=endpoint.method,
            path=endpoint.path,
            summary=endpoint.summary,
            score=round(score, 4),
        )
        for endpoint, score in scored
    ]
    return ApiResponse(
        data=EndpointSearchResponse(
            items=items, total=total, page=page, page_size=page_size
        )
    )


@router.get(
    "/endpoints/by-chunk/{chunk_id}", response_model=ApiResponse[EndpointDetailResponse]
)
def resolve_endpoint_by_chunk(
    chunk_id: int,
    current_user: CurrentUser,
    db: Session = Depends(get_db),
) -> ApiResponse[EndpointDetailResponse]:
    endpoint = endpoint_search_service.resolve_by_chunk(db, chunk_id)
    document = db.get(Document, endpoint.document_id)
    payload = endpoint_search_service.endpoint_payload(endpoint, document)
    return ApiResponse(data=EndpointDetailResponse(**payload))


@router.get("/endpoints/{endpoint_id}", response_model=ApiResponse[EndpointDetailResponse])
def get_endpoint_detail(
    endpoint_id: int,
    current_user: CurrentUser,
    db: Session = Depends(get_db),
) -> ApiResponse[EndpointDetailResponse]:
    endpoint, document = endpoint_search_service.get_endpoint(db, endpoint_id)
    payload = endpoint_search_service.endpoint_payload(endpoint, document)
    return ApiResponse(data=EndpointDetailResponse(**payload))


@router.post(
    "/endpoints/{endpoint_id}/examples", response_model=ApiResponse[ExampleResponse]
)
def generate_example(
    endpoint_id: int,
    payload: ExampleRequest,
    current_user: CurrentUser,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[ExampleResponse]:
    endpoint, _document = endpoint_search_service.get_endpoint(db, endpoint_id)
    base_url = None
    if payload.env_id is not None:
        base_url = environment_service.get_environment(db, payload.env_id).base_url
    try:
        code = example_generator.generate(endpoint, payload.lang, base_url)
    except ValueError as exc:
        raise BusinessException(str(exc), code=40001, status_code=400) from exc
    return ApiResponse(data=ExampleResponse(lang=payload.lang, code=code))


@router.post(
    "/endpoints/{endpoint_id}/invoke", response_model=ApiResponse[InvokeResponse]
)
async def invoke_endpoint(
    endpoint_id: int,
    payload: InvokeRequest,
    current_user: CurrentUser,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[InvokeResponse]:
    result = await proxy_service.invoke(
        db,
        settings,
        current_user,
        endpoint_id,
        env_id=payload.env_id,
        params=payload.params.model_dump(),
        confirm=payload.confirm,
    )
    return ApiResponse(data=InvokeResponse(**result))


@router.get("/environments", response_model=ApiResponse[list[EnvironmentResponse]])
def list_environments(
    current_user: CurrentUser,
    include_inactive: bool = Query(default=False),
    db: Session = Depends(get_db),
) -> ApiResponse[list[EnvironmentResponse]]:
    environments = environment_service.list_environments(
        db, include_inactive=include_inactive and current_user.role == "admin"
    )
    return ApiResponse(data=[environment_response(item) for item in environments])


@router.post(
    "/environments", response_model=ApiResponse[EnvironmentResponse], status_code=201
)
def create_environment(
    payload: EnvironmentCreate,
    current_user: Annotated[object, Depends(require_admin)],
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[EnvironmentResponse]:
    environment = environment_service.create_environment(
        db,
        settings,
        name=payload.name,
        base_url=payload.base_url,
        credential=payload.credential.model_dump() if payload.credential else None,
        allow_methods=payload.allow_methods,
        status=payload.status,
    )
    return ApiResponse(data=environment_response(environment))


@router.put(
    "/environments/{env_id}", response_model=ApiResponse[EnvironmentResponse]
)
def update_environment(
    env_id: int,
    payload: EnvironmentUpdate,
    current_user: Annotated[object, Depends(require_admin)],
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[EnvironmentResponse]:
    environment = environment_service.update_environment(
        db,
        settings,
        env_id,
        name=payload.name,
        base_url=payload.base_url,
        credential=payload.credential.model_dump() if payload.credential else None,
        allow_methods=payload.allow_methods,
        status=payload.status,
    )
    return ApiResponse(data=environment_response(environment))


@router.delete("/environments/{env_id}", response_model=ApiResponse[None])
def delete_environment(
    env_id: int,
    current_user: Annotated[object, Depends(require_admin)],
    db: Session = Depends(get_db),
) -> ApiResponse[None]:
    environment_service.delete_environment(db, env_id)
    return ApiResponse(data=None)


@router.get(
    "/environments/{env_id}/whitelist",
    response_model=ApiResponse[list[WhitelistResponse]],
)
def list_whitelist(
    env_id: int,
    current_user: Annotated[object, Depends(require_admin)],
    db: Session = Depends(get_db),
) -> ApiResponse[list[WhitelistResponse]]:
    environment_service.get_environment(db, env_id)
    rules = whitelist_service.list_rules(db, env_id)
    return ApiResponse(data=[whitelist_response(rule) for rule in rules])


@router.post(
    "/environments/{env_id}/whitelist",
    response_model=ApiResponse[WhitelistResponse],
    status_code=201,
)
def create_whitelist(
    env_id: int,
    payload: WhitelistCreate,
    current_user: Annotated[object, Depends(require_admin)],
    db: Session = Depends(get_db),
) -> ApiResponse[WhitelistResponse]:
    environment_service.get_environment(db, env_id)
    rule = whitelist_service.create_rule(
        db,
        env_id,
        domain=payload.domain,
        path_pattern=payload.path_pattern,
        methods=payload.methods,
    )
    return ApiResponse(data=whitelist_response(rule))


@router.put("/whitelist/{rule_id}", response_model=ApiResponse[WhitelistResponse])
def update_whitelist(
    rule_id: int,
    payload: WhitelistUpdate,
    current_user: Annotated[object, Depends(require_admin)],
    db: Session = Depends(get_db),
) -> ApiResponse[WhitelistResponse]:
    rule = whitelist_service.update_rule(
        db,
        rule_id,
        domain=payload.domain,
        path_pattern=payload.path_pattern,
        methods=payload.methods,
    )
    return ApiResponse(data=whitelist_response(rule))


@router.delete("/whitelist/{rule_id}", response_model=ApiResponse[None])
def delete_whitelist(
    rule_id: int,
    current_user: Annotated[object, Depends(require_admin)],
    db: Session = Depends(get_db),
) -> ApiResponse[None]:
    whitelist_service.delete_rule(db, rule_id)
    return ApiResponse(data=None)


@router.get("/audits", response_model=ApiResponse[AuditListResponse])
def list_audits(
    admin: Annotated[object, Depends(require_admin)],
    user_id: int | None = Query(default=None),
    env_id: int | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
) -> ApiResponse[AuditListResponse]:
    rows, total = proxy_service.list_audits(
        db, user_id=user_id, env_id=env_id, page=page, page_size=page_size
    )
    items = [
        AuditResponse(
            id=audit.id,
            user_id=audit.user_id,
            username=username,
            env_id=audit.env_id,
            env_name=env_name,
            endpoint_id=audit.endpoint_id,
            method=audit.method,
            path=audit.path,
            req_param_keys=audit.req_param_keys or [],
            req_hash=audit.req_hash,
            resp_status=audit.resp_status,
            latency_ms=audit.latency_ms,
            created_at=audit.created_at,
        )
        for audit, username, env_name in rows
    ]
    return ApiResponse(
        data=AuditListResponse(items=items, total=total, page=page, page_size=page_size)
    )
