"""One transaction per receipt, including the items it creates."""

from uuid import UUID

from fastapi import APIRouter, Request

from app.db import SessionDep
from app.routers.items import _caller, _write
from app.routers.records import Limit, Offset
from app.schemas import acquisitions as schema
from app.schemas.records import Page
from app.services import acquisitions
from app.services.read_snapshot import begin_read_snapshot

router = APIRouter(prefix="/acquisitions", tags=["acquisitions"])


@router.post("", status_code=201)
async def create(
    request: Request, session: SessionDep, payload: schema.NewAcquisition
) -> schema.Acquisition:
    return await _write(session, _caller(request), acquisitions.create, payload)


@router.get("")
async def page(
    request: Request, session: SessionDep, offset: Offset = 0, limit: Limit = 50
) -> Page[schema.Header]:
    return await acquisitions.page(session, _caller(request), offset, limit)


@router.get("/{record_id}")
async def read(request: Request, session: SessionDep, record_id: UUID) -> schema.Acquisition:
    await begin_read_snapshot(session)
    return await acquisitions.read(session, _caller(request), record_id)


@router.patch("/{record_id}")
async def edit(
    request: Request, session: SessionDep, record_id: UUID, payload: schema.EditAcquisition
) -> schema.Acquisition:
    return await _write(session, _caller(request), acquisitions.edit, record_id, payload)
