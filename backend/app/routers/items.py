"""Item and tag settings routes. Only this REST boundary commits an operation."""

from uuid import UUID

from fastapi import APIRouter, Request

from app.auth.dependency import REQUEST_PRINCIPAL_ATTR
from app.db import SessionDep
from app.routers.records import Limit, Offset
from app.schemas import history as history_schema
from app.schemas import item_lists
from app.schemas import items as schema
from app.schemas.records import Name, Page
from app.services import asset_tags, audit_log, history, items
from app.services import item_lists as lists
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


@router.get("/items", tags=["items"], response_model_exclude_unset=True)
async def list_items(
    request: Request,
    session: SessionDep,
    offset: Offset = 0,
    limit: Limit = 50,
    include_archived: bool = False,
    section_id: UUID | None = None,
    entry: item_lists.Entry | None = None,
    parts: item_lists.Parts | None = None,
    role: str | None = None,
    q: Name | None = None,
    all_sections: bool = False,
) -> Page[item_lists.Row]:
    await begin_read_snapshot(session)
    return await lists.page(
        session,
        _caller(request),
        offset=offset,
        limit=limit,
        include_archived=include_archived,
        section_id=section_id,
        entry=entry,
        parts=parts,
        role=role,
        q=q,
        all_sections=all_sections,
    )


@router.get("/item-counts", tags=["items"])
async def item_counts(
    request: Request,
    session: SessionDep,
    section_id: UUID | None = None,
) -> item_lists.Counts:
    await begin_read_snapshot(session)
    return await lists.counts(session, _caller(request), section_id)


@router.post("/items", tags=["items"], status_code=201, response_model_exclude_unset=True)
async def create(request: Request, session: SessionDep, payload: schema.NewItem) -> schema.Item:
    return await _write(session, _caller(request), items.create, payload)


@router.get("/items/{record_id}", tags=["items"], response_model_exclude_unset=True)
async def read(request: Request, session: SessionDep, record_id: str) -> schema.Item:
    await begin_read_snapshot(session)
    return await items.read(session, _caller(request), record_id)


@router.get("/items/{record_id}/events", tags=["items"])
async def events(
    request: Request,
    session: SessionDep,
    record_id: str,
    offset: Offset = 0,
    limit: Limit = 50,
) -> Page[history_schema.Event]:
    await begin_read_snapshot(session)
    return await history.page(session, _caller(request), record_id, offset=offset, limit=limit)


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
