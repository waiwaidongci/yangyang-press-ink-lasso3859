from datetime import datetime
from typing import Annotated, Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


CODE = Annotated[str, Field(min_length=1, max_length=48, pattern=r"^[A-Za-z0-9._-]+$")]
BORROWER = Annotated[str, Field(min_length=1, max_length=80)]


class RecipeFeatures(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    viscosity_s: float = Field(ge=10, le=150)
    humidity_pct: float = Field(ge=0, le=100)
    ink_temp_c: float = Field(ge=5, le=65)
    press_speed: float = Field(ge=0, le=20000)
    return_flow_ml: float = Field(ge=0, le=2000)
    mix_minutes: float = Field(ge=0, le=90)


class RecipeInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    code: CODE
    features: RecipeFeatures


class PieceInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    code: CODE
    density: float = Field(ge=0, le=5, allow_inf_nan=False)


class TrayInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: str = Field(min_length=3, max_length=120, pattern=r"^[^/\\]+$")
    run_id: UUID
    recipes: list[RecipeInput] = Field(min_length=1, max_length=200)
    pieces: list[PieceInput] = Field(min_length=1, max_length=200)
    borrower: BORROWER | None = None


class LendInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    pieces: list[CODE] = Field(min_length=1, max_length=200)
    borrower: BORROWER


class ReturnInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    piece: CODE


class LabelInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    piece: CODE
    recipe: CODE


class ReissueInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    piece: CODE
    borrower: BORROWER | None = None


class TrayItem(BaseModel):
    id: UUID
    name: str
    run_id: UUID
    version: int
    created_at: datetime
    updated_at: datetime


class TrayDetail(TrayItem):
    state: dict[str, Any]


class ReceiptResult(BaseModel):
    tray_id: UUID
    receipt: str
    action: str
    result: dict[str, Any]
