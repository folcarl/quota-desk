"""Disposable single-worker booking sandbox, served on loopback."""
import os
import secrets
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated
from uuid import UUID, uuid4

import asyncpg
import jwt
from fastapi import Depends, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict

from . import ledger

ROOT = Path(__file__).resolve().parent
BASE = "/api/v1"
AUTH = HTTPBearer(auto_error=False)


@asynccontextmanager
async def lifespan(app: FastAPI):
    if os.getenv("QUOTA_DEMO") != "1" or os.getenv("PGHOST") not in {"db", "127.0.0.1", "localhost"}:
        raise RuntimeError("Use the isolated local demo database")
    scope = "demo_" + uuid4().hex
    app.state.secret = secrets.token_bytes(32)
    admin = await asyncpg.connect()
    try:
        await admin.execute(f'CREATE SCHEMA "{scope}"')
        try:
            async with admin.transaction():
                await admin.execute(f'SET LOCAL search_path TO "{scope}"')
                await admin.execute((ROOT / "quota.sql").read_text(encoding="utf-8"))
            async with asyncpg.create_pool(
                min_size=2, max_size=16, server_settings={"search_path": scope}
            ) as pool:
                app.state.pool = pool
                yield
        finally:
            await admin.execute(f'DROP SCHEMA "{scope}" CASCADE')
    finally:
        await admin.close()


app = FastAPI(title="Quota Desk", version="1.0.0", lifespan=lifespan)


@app.exception_handler(ledger.RuleError)
async def failed(request, exc):
    return JSONResponse({"code": exc.code, "message": exc.message}, status_code=exc.status)


@app.exception_handler(RequestValidationError)
async def invalid(request, exc):
    return JSONResponse({"code": "INPUT", "message": "Expected UUID fields"}, status_code=422)


class Reservation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    station_id: UUID
    candidate_id: UUID
    request_id: UUID


async def guard(request: Request, auth: Annotated[HTTPAuthorizationCredentials | None, Depends(AUTH)]):
    try:
        if auth is None:
            raise ValueError
        claims = jwt.decode(auth.credentials, request.app.state.secret, algorithms=["HS256"],
                            audience="quota-demo", options={"require": ["exp", "sub", "aud"]})
        return UUID(claims["sub"])
    except (jwt.InvalidTokenError, ValueError, TypeError) as exc:
        raise ledger.RuleError("AUTH", "Issue a fresh fixture token", 401) from exc


Station = Annotated[UUID, Depends(guard)]


@app.get(BASE + "/health")
async def health():
    return {"status": "ready"}


@app.post(BASE + "/demo/fixtures", status_code=201)
async def create_fixture():
    """Create 100 synthetic rows and return 80 distinct candidates, one slot and a scoped token."""
    async with app.state.pool.acquire() as con:
        station, people = await ledger.seed(con)
    token = jwt.encode({"sub": str(station), "aud": "quota-demo", "exp": int(time.time()) + 600},
                       app.state.secret, algorithm="HS256")
    return {"station_id": station, "candidates": people, "token": token, "input_count": 100}


@app.post(BASE + "/bookings")
async def create_booking(item: Reservation, station: Station):
    if station != item.station_id:
        raise ledger.RuleError("SCOPE", "Wrong station", 403)
    async with app.state.pool.acquire() as con:
        booking, replay = await ledger.reserve(con, station, item.candidate_id, item.request_id)
    return {"booking": booking, "replay": replay}


@app.post(BASE + "/bookings/{booking_id}/cancel")
async def cancel_booking(booking_id: UUID, station: Station):
    async with app.state.pool.acquire() as con:
        booking, replay = await ledger.cancel(con, station, booking_id)
    return {"booking": booking, "replay": replay}


@app.get(BASE + "/demo/ledger")
async def get_ledger(station: Station):
    async with app.state.pool.acquire() as con:
        return await ledger.summary(con, station)


STATIC = ROOT.parent / "static"
if STATIC.is_dir():
    app.mount("/", StaticFiles(directory=STATIC, html=True), name="workspace")
