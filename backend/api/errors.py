"""HTTP answers for domain errors raised by the service layer."""

from __future__ import annotations

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from backend.services.errors import DomainError


def register_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(DomainError)
    async def domain_error_handler(request: Request, exc: DomainError) -> JSONResponse:
        return JSONResponse(status_code=exc.status_code, content={"detail": exc.message}, headers=exc.headers)

    @app.exception_handler(NotImplementedError)
    async def not_supported_handler(request: Request, exc: NotImplementedError) -> JSONResponse:
        # Raised by the Neo4j data layer for features that only MongoDB supports.
        return JSONResponse(status_code=501, content={"detail": "This feature needs the MongoDB data layer"})
