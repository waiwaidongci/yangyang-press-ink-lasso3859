from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query

from src.cache import write_allowed
from src.enums import Role
from src.errors import Problem
from src.principal import current_user, require
from src.schemas.lending import (LabelInput, LendInput, ReissueInput, ReturnInput, TrayDetail, TrayInput, TrayItem,
                                 ReceiptResult)
from src.services import lending


router = APIRouter(prefix="/trays", tags=["Colour-sample lending desk"])


def receipt_key(value: Annotated[str | None, Header(alias="Idempotency-Key", min_length=8, max_length=96)] = None):
    if value is None:
        raise Problem(400, "receipt_required", "Send an Idempotency-Key; the desk never applies a receipt twice.")
    return value


@router.get("", response_model=list[TrayItem])
def list_trays(
    limit: Annotated[int, Query(ge=1, le=100)] = 30,
    offset: Annotated[int, Query(ge=0)] = 0,
    _user=Depends(current_user),
):
    return lending.list_trays(limit, offset)


@router.post("", response_model=TrayDetail, status_code=201)
def open_tray(data: TrayInput, user=Depends(require(Role.ANALYST))):
    if not write_allowed(f"tray:{user['id']}", 12):
        raise Problem(429, "tray_limited", "Tray quota reached.")
    return lending.create(data, user["id"])


@router.get("/{tray_id}", response_model=TrayDetail)
def inspect_tray(tray_id: UUID, _user=Depends(current_user)):
    return lending.detail(tray_id)


@router.post("/{tray_id}/lend", response_model=ReceiptResult)
def lend(
    tray_id: UUID,
    data: LendInput,
    key=Depends(receipt_key),
    user=Depends(require(Role.ANALYST)),
):
    if not write_allowed(f"desk:{user['id']}", 60):
        raise Problem(429, "desk_limited", "Desk action quota reached.")
    return lending.lend(tray_id, key, data, user["id"])


@router.post("/{tray_id}/return", response_model=ReceiptResult)
def return_piece(
    tray_id: UUID,
    data: ReturnInput,
    key=Depends(receipt_key),
    user=Depends(require(Role.ANALYST)),
):
    if not write_allowed(f"desk:{user['id']}", 60):
        raise Problem(429, "desk_limited", "Desk action quota reached.")
    return lending.return_piece(tray_id, key, data, user["id"])


@router.post("/{tray_id}/label", response_model=ReceiptResult)
def label(
    tray_id: UUID,
    data: LabelInput,
    key=Depends(receipt_key),
    user=Depends(require(Role.ANALYST)),
):
    if not write_allowed(f"desk:{user['id']}", 60):
        raise Problem(429, "desk_limited", "Desk action quota reached.")
    return lending.label(tray_id, key, data, user["id"])


@router.post("/{tray_id}/reissue", response_model=ReceiptResult)
def reissue(
    tray_id: UUID,
    data: ReissueInput,
    key=Depends(receipt_key),
    user=Depends(require(Role.ANALYST)),
):
    if not write_allowed(f"desk:{user['id']}", 60):
        raise Problem(429, "desk_limited", "Desk action quota reached.")
    return lending.reissue(tray_id, key, data, user["id"])
