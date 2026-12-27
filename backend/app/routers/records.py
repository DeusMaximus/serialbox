"""Reference record routes. Each collection has its own request and response models."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, Request

from app import models
from app.auth.dependency import REQUEST_PRINCIPAL_ATTR
from app.db import SessionDep
from app.schemas import records as schema
from app.services import records

router = APIRouter(tags=["references"])
Offset = Annotated[int, Query(ge=0, le=2**31 - 1)]
Limit = Annotated[int, Query(ge=1, le=100)]


def _caller(request: Request):
    return getattr(request.state, REQUEST_PRINCIPAL_ATTR)


def _collection(path, model, new, edit, response):
    # Bind the concrete body models here so FastAPI and the refusal registry both
    # see the actual schema on every endpoint.
    @router.post(path, response_model=response, status_code=201)
    async def create(request: Request, session: SessionDep, payload: new):
        return await records.write(session, _caller(request), payload)

    if model is not models.ProductSlot:

        @router.get(path, response_model=schema.Page[response])
        async def list_records(
            request: Request,
            session: SessionDep,
            offset: Offset = 0,
            limit: Limit = 50,
            include_archived: bool = False,
        ):
            return await records.page(
                session,
                _caller(request),
                model,
                offset=offset,
                limit=limit,
                include_archived=include_archived,
            )

    if edit is not None:

        @router.get(path + "/{record_id}", response_model=response)
        async def get_record(request: Request, session: SessionDep, record_id: UUID):
            return await records.read(session, _caller(request), model, record_id)

        @router.patch(path + "/{record_id}", response_model=response)
        async def update(request: Request, session: SessionDep, record_id: UUID, payload: edit):
            return await records.write(session, _caller(request), payload, record_id)


_collection("/people", models.Person, schema.NewPerson, schema.EditPerson, schema.Person)
_collection("/places", models.Place, schema.NewPlace, schema.EditPlace, schema.Place)
_collection("/parties", models.Party, schema.NewParty, schema.EditParty, schema.Party)
_collection(
    "/categories", models.Category, schema.NewCategory, schema.EditCategory, schema.Category
)
_collection("/products", models.Product, schema.NewProduct, schema.EditProduct, schema.Product)
_collection("/product-slots", models.ProductSlot, schema.NewSlot, schema.EditSlot, schema.Slot)
_collection("/product-fields", models.Field, schema.NewField, None, schema.ProductField)


@router.get("/product-slots", response_model=schema.Page[schema.Slot])
async def list_slots(
    request: Request,
    session: SessionDep,
    offset: Offset = 0,
    limit: Limit = 50,
    include_archived: bool = False,
    product_id: UUID | None = None,
):
    return await records.page(
        session,
        _caller(request),
        models.ProductSlot,
        offset=offset,
        limit=limit,
        include_archived=include_archived,
        product_id=product_id,
    )
