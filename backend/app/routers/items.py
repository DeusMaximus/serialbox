"""Item and tag settings routes. Only this REST boundary commits an operation."""

from fastapi import APIRouter, Request

from app.auth.dependency import REQUEST_PRINCIPAL_ATTR
from app.db import SessionDep
from app.schemas import items as schema
from app.services import asset_tags, audit_log, items
from app.services.operations import Operation
from app.services.read_snapshot import begin_read_snapshot

router = APIRouter()


def _caller(request: Request):
    return getattr(request.state, REQUEST_PRINCIPAL_ATTR)


async def _write(session, principal, action, *args):
    operation = await Operation.start(session, principal, audit_log.rest_actor(principal))
    result = await action(operation, *args)
    await operation.record()
    await session.commit()
    return result


@router.post("/items", tags=["items"], status_code=201, response_model_exclude_unset=True)
async def create(request: Request, session: SessionDep, payload: schema.NewItem) -> schema.Item:
    return await _write(session, _caller(request), items.create, payload)


@router.get("/items/{record_id}", tags=["items"], response_model_exclude_unset=True)
async def read(request: Request, session: SessionDep, record_id: str) -> schema.Item:
    await begin_read_snapshot(session)
    return await items.read(session, _caller(request), record_id)


@router.patch("/items/{record_id}", tags=["items"], response_model_exclude_unset=True)
async def edit(
    request: Request, session: SessionDep, record_id: str, payload: schema.EditItem
) -> schema.Item:
    return await _write(session, _caller(request), items.edit, record_id, payload)


@router.get("/asset-tag-settings", tags=["items"])
async def settings(request: Request, session: SessionDep) -> schema.TagSettings:
    await begin_read_snapshot(session)
    return await asset_tags.read_settings(session, _caller(request))


@router.patch("/asset-tag-settings", tags=["settings"])
async def configure(
    request: Request, session: SessionDep, payload: schema.EditTags
) -> schema.TagSettings:
    return await _write(session, _caller(request), asset_tags.configure, payload)
