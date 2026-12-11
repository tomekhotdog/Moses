"""A FastAPI router with dependencies, as the "Bigger Applications" chapter
of the FastAPI tutorial builds one."""

from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException

from .database import Session, get_session
from .schemas import Item, ItemCreate


async def get_token_header(x_token: Annotated[str, Header()]):
    if x_token != "fake-super-secret-token":
        raise HTTPException(status_code=400, detail="X-Token header invalid")


router = APIRouter(
    prefix="/items",
    tags=["items"],
    dependencies=[Depends(get_token_header)],
    responses={404: {"description": "Not found"}},
)


@router.get("/", response_model=list[Item])
async def read_items(session: Annotated[Session, Depends(get_session)], skip: int = 0, limit: int = 100):
    return session.items(skip=skip, limit=limit)


@router.get("/{item_id}", response_model=Item)
async def read_item(item_id: int, session: Annotated[Session, Depends(get_session)]):
    item = session.item(item_id)
    if item is None:
        raise HTTPException(status_code=404, detail="Item not found")
    return item


@router.post("/", response_model=Item, status_code=201)
async def create_item(item: ItemCreate, session: Annotated[Session, Depends(get_session)]):
    return session.add_item(item)
