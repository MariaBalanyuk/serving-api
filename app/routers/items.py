
import uuid

from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    Header,
    status,
)
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.models import Item, User, IdempotencyRecord
from app.schemas import ItemCreate, ItemResponse
from app.dependencies import get_current_user
from app.middleware.rate_limit import rate_limit
from app.services.idempotency import generate_request_hash


router = APIRouter(
    prefix="/items",
    tags=["Items"],
    dependencies=[Depends(rate_limit)],
)


@router.post(
    "/",
    status_code=status.HTTP_201_CREATED,
)
async def create_item(
    data: ItemCreate,
    idempotency_key: str = Header(
        ...,
        alias="Idempotency-Key",
        min_length=1,
        max_length=255,
    ),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    payload = data.model_dump()
    request_hash = generate_request_hash(payload)

    # Atomically reserve the idempotency key.
    statement = (
        insert(IdempotencyRecord)
        .values(
            user_id=current_user.id,
            key=idempotency_key,
            request_hash=request_hash,
            response_status=0,
            response_body={},
        )
        .on_conflict_do_nothing(
            constraint="uq_idempotency_user_key"
        )
        .returning(IdempotencyRecord.id)
    )

    result = await db.execute(statement)
    inserted_id = result.scalar_one_or_none()

    if inserted_id is None:
        existing_result = await db.execute(
            select(IdempotencyRecord).where(
                IdempotencyRecord.user_id == current_user.id,
                IdempotencyRecord.key == idempotency_key,
            )
        )

        existing = existing_result.scalar_one()

        if existing.request_hash != request_hash:
            raise HTTPException(
                status_code=409,
                detail="Idempotency key reused with different payload",
            )

        if existing.response_status == 0:
            raise HTTPException(
                status_code=409,
                detail="Request is still processing",
            )

        return JSONResponse(
            status_code=existing.response_status,
            content=existing.response_body,
        )

    # Execute operation only once.
    item = Item(
        name=data.name,
        description=data.description,
        owner_id=current_user.id,
    )

    db.add(item)
    await db.flush()

    response = ItemResponse.model_validate(item)
    response_body = response.model_dump(mode="json")

    record_result = await db.execute(
        select(IdempotencyRecord).where(
            IdempotencyRecord.id == inserted_id
        )
    )

    record = record_result.scalar_one()
    record.response_status = 201
    record.response_body = response_body

    return JSONResponse(
        status_code=201,
        content=response_body,
    )


@router.get("/", response_model=list[ItemResponse])
async def get_items(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(
        select(Item)
        .where(Item.owner_id == current_user.id)
        .order_by(Item.created_at.desc())
    )

    return result.scalars().all()


@router.get("/{item_id}", response_model=ItemResponse)
async def get_item(
    item_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(
        select(Item).where(
            Item.id == item_id,
            Item.owner_id == current_user.id,
        )
    )

    item = result.scalar_one_or_none()

    if not item:
        raise HTTPException(
            status_code=404,
            detail="Item not found",
        )

    return item


@router.delete("/{item_id}", status_code=204)
async def delete_item(
    item_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(
        select(Item).where(
            Item.id == item_id,
            Item.owner_id == current_user.id,
        )
    )

    item = result.scalar_one_or_none()

    if not item:
        raise HTTPException(
            status_code=404,
            detail="Item not found",
        )

    await db.delete(item)
