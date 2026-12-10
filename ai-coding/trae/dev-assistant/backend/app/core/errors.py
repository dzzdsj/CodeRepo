import logging
from typing import Any

from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

logger = logging.getLogger(__name__)


class BusinessException(Exception):
    def __init__(
        self,
        msg: str,
        *,
        code: int = 40000,
        status_code: int = 400,
        data: Any = None,
    ) -> None:
        super().__init__(msg)
        self.msg = msg
        self.code = code
        self.status_code = status_code
        self.data = data


def error_response(
    *,
    status_code: int,
    code: int,
    msg: str,
    data: Any = None,
) -> JSONResponse:
    content = {"code": code, "msg": msg, "data": data}
    return JSONResponse(status_code=status_code, content=jsonable_encoder(content))


def register_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(BusinessException)
    async def handle_business_exception(
        request: Request, exc: BusinessException
    ) -> JSONResponse:
        return error_response(
            status_code=exc.status_code,
            code=exc.code,
            msg=exc.msg,
            data=exc.data,
        )

    @app.exception_handler(RequestValidationError)
    async def handle_validation_exception(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        return error_response(
            status_code=400,
            code=40001,
            msg="参数校验失败",
            data={"errors": exc.errors()},
        )

    @app.exception_handler(StarletteHTTPException)
    async def handle_http_exception(
        request: Request, exc: StarletteHTTPException
    ) -> JSONResponse:
        if exc.status_code == 404:
            code, msg = 40401, "资源不存在"
        else:
            code, msg = exc.status_code, str(exc.detail)
        return error_response(status_code=exc.status_code, code=code, msg=msg)

    @app.exception_handler(Exception)
    async def handle_unhandled_exception(request: Request, exc: Exception) -> JSONResponse:
        logger.error(
            "Unhandled request exception",
            exc_info=(type(exc), exc, exc.__traceback__),
        )
        return error_response(
            status_code=500,
            code=50001,
            msg="服务内部错误",
        )
