"""Containment shares the item transaction boundary."""

from uuid import UUID

from fastapi import APIRouter, Request

from app.db import SessionDep
from app.routers.items import _caller, _write
from app.schemas import containment as schema
from app.services import containment
from app.services.read_snapshot import begin_read_snapshot

router = APIRouter(tags=["containment"])


@router.get("/items/{record_id}/slots")
async def slots(request: Request, session: SessionDep, record_id: str) -> list[schema.Slot]:
    await begin_read_snapshot(session)
    return await containment.slots(session, _caller(request), record_id)


@router.get("/items/{record_id}/tree")
async def tree(request: Request, session: SessionDep, record_id: str) -> list[schema.Node]:
    await begin_read_snapshot(session)
    return await containment.composition(session, _caller(request), record_id)


@router.post("/items/{record_id}/install", status_code=201)
async def install(
    request: Request, session: SessionDep, record_id: str, payload: schema.Destination
) -> schema.Stay:
    return await _write(session, _caller(request), containment.install, record_id, payload)


@router.post("/items/{record_id}/move", status_code=201)
async def move(
    request: Request, session: SessionDep, record_id: str, payload: schema.Destination
) -> schema.Stay:
    return await _write(session, _caller(request), containment.move, record_id, payload)


@router.post("/items/{record_id}/remove", status_code=201)
async def remove(
    request: Request, session: SessionDep, record_id: str, payload: schema.Removal
) -> schema.Stay:
    return await _write(session, _caller(request), containment.remove, record_id, payload)


@router.patch("/installations/{record_id}")
async def amend(
    request: Request, session: SessionDep, record_id: UUID, payload: schema.Amendment
) -> schema.Stay:
    return await _write(session, _caller(request), containment.amend, record_id, payload)
