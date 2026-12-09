import hashlib
import json
import logging
import os
import sqlite3
from contextlib import asynccontextmanager
from pathlib import Path
from secrets import compare_digest, token_hex
from time import perf_counter
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi import Path as PathParam
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.security import APIKeyHeader
from starlette.exceptions import HTTPException as StarletteHTTPException

from .demo import USERS, key_variable
from .models import (
    MAX_SQLITE_INTEGER,
    Booking,
    BookingRequest,
    ErrorResponse,
    Health,
    Room,
    RoomFilters,
)
from .storage import RoomNotFound, SlotTaken, Storage

LOG = logging.getLogger("studyspace")
LOG.addHandler(logging.StreamHandler())
LOG.setLevel(logging.INFO)
LOG.propagate = False

KEY_HEADER = APIKeyHeader(name="X-API-Key", auto_error=False)
ERROR_DESCRIPTIONS = {
    401: "A valid API key is required",
    404: "The requested resource was not found",
    409: "This room already has a booking that overlaps the requested slot",
    422: "The request failed validation",
    500: "Unexpected server error",
    503: "Database unavailable or busy",
}


def error_responses(*codes: int):
    return {
        code: {"model": ErrorResponse, "description": ERROR_DESCRIPTIONS[code]} for code in codes
    }


def error_response(status: int, message: str, *, issues=(), headers=None):
    return JSONResponse(
        {"error": {"status": status, "message": message, "issues": list(issues)}},
        status_code=status,
        headers=headers,
    )


def digest(key: str) -> bytes:
    return hashlib.sha256(key.encode("utf-8")).digest()


def create_app(db_path: Path | None = None, api_keys: dict[str, str] | None = None) -> FastAPI:
    store = Storage(
        db_path if db_path is not None else Path(os.getenv("STUDYSPACE_DB", "data/studyspace.db"))
    )
    keys = (
        api_keys
        if api_keys is not None
        else {user: os.getenv(key_variable(user), "") for user in USERS}
    )
    key_hashes = {user: digest(key) for user, key in keys.items()}

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        if (
            set(keys) != set(USERS)
            or any(
                len(key) < 32 or not key.isascii() or not key.isprintable() for key in keys.values()
            )
            or len(set(key_hashes.values())) != len(USERS)
        ):
            raise RuntimeError(
                "Set distinct STUDYSPACE_ALICE_KEY and STUDYSPACE_BOB_KEY values "
                "with at least 32 printable ASCII characters"
            )
        store.initialize()
        yield

    app = FastAPI(
        title="StudySpace API",
        version="1.0.0",
        description=(
            "Find and reserve campus study rooms. Enter your X-API-Key through Authorize "
            "to manage your bookings. Supply timestamps with a UTC offset or Z. "
            "Booking ranges include their start and exclude their end."
        ),
        lifespan=lifespan,
        responses=error_responses(500, 503),
    )

    @app.middleware("http")
    async def log_request(request: Request, call_next):
        request_id = token_hex(12)
        started = perf_counter()
        status = 500
        try:
            response = await call_next(request)
            status = response.status_code
            response.headers["X-Request-ID"] = request_id
            return response
        finally:
            route = request.scope.get("route")
            LOG.info(
                json.dumps(
                    {
                        "event": "http_request",
                        "request_id": request_id,
                        "method": request.method,
                        "route": getattr(route, "path", None),
                        "status": status,
                        "duration_ms": round((perf_counter() - started) * 1000, 2),
                    }
                )
            )

    @app.exception_handler(StarletteHTTPException)
    async def handle_http_error(_request, exc):
        return error_response(exc.status_code, str(exc.detail), headers=exc.headers)

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(_request, exc):
        issues = [{"location": issue["loc"], "message": issue["msg"]} for issue in exc.errors()]
        return error_response(422, "Request validation failed", issues=issues)

    @app.exception_handler(sqlite3.OperationalError)
    async def handle_database_error(_request, exc):
        code = getattr(exc, "sqlite_errorcode", 0) & 0xFF
        if code in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
            return error_response(
                503, "Database busy. Try again shortly.", headers={"Retry-After": "1"}
            )
        LOG.error(json.dumps({"event": "database_error", "sqlite_error_code": code}))
        return error_response(500, ERROR_DESCRIPTIONS[500])

    @app.exception_handler(Exception)
    async def handle_internal_error(_request, _exc):
        return error_response(500, ERROR_DESCRIPTIONS[500])

    def signed_in_user(key: Annotated[str | None, Depends(KEY_HEADER)]) -> str:
        if key:
            supplied_hash = digest(key)
            for user, expected_hash in key_hashes.items():
                if compare_digest(supplied_hash, expected_hash):
                    return user
        raise HTTPException(
            401, "A valid API key is required", headers={"WWW-Authenticate": "APIKey"}
        )

    @app.get("/v1/health", tags=["Health"])
    def health() -> Health:
        """Check that the booking database is readable."""
        try:
            store.check_health()
        except sqlite3.Error:
            raise HTTPException(503, "Booking database unavailable") from None
        return Health(status="ok")

    @app.get("/v1/rooms", tags=["Rooms"], responses=error_responses(422))
    def list_rooms(filters: Annotated[RoomFilters, Query()]) -> list[Room]:
        """List rooms, optionally requiring a minimum capacity and an available time range."""
        return store.rooms(filters)

    @app.get("/v1/bookings", tags=["Bookings"], responses=error_responses(401))
    def list_bookings(owner: Annotated[str, Depends(signed_in_user)]) -> list[Booking]:
        """List the active bookings belonging to the authenticated user."""
        return store.bookings(owner)

    @app.post(
        "/v1/bookings",
        tags=["Bookings"],
        status_code=201,
        responses=error_responses(401, 404, 409, 422),
    )
    def create_booking(
        booking: BookingRequest, owner: Annotated[str, Depends(signed_in_user)]
    ) -> Booking:
        """Reserve a room for the authenticated user."""
        try:
            return store.reserve(owner, booking)
        except RoomNotFound:
            raise HTTPException(404, "Room not found") from None
        except SlotTaken:
            raise HTTPException(409, ERROR_DESCRIPTIONS[409]) from None

    @app.delete(
        "/v1/bookings/{booking_id}",
        tags=["Bookings"],
        status_code=204,
        responses=error_responses(401, 404, 422),
    )
    def cancel_booking(
        booking_id: Annotated[int, PathParam(gt=0, le=MAX_SQLITE_INTEGER)],
        owner: Annotated[str, Depends(signed_in_user)],
    ) -> Response:
        """Cancel an active booking belonging to the authenticated user."""
        if not store.cancel(owner, booking_id):
            raise HTTPException(404, "Booking not found")
        return Response(status_code=204)

    return app
