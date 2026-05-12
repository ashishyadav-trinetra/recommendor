from pydantic import BaseModel, Field
from typing import Optional
from decimal import Decimal


class MedicineBase(BaseModel):
    id: int
    name: str
    manufacturer: Optional[str] = None
    price: Optional[Decimal] = None
    is_discontinued: bool = False
    medicine_type: Optional[str] = None
    pack_size: Optional[str] = None
    composition1: Optional[str] = None
    composition2: Optional[str] = None

    model_config = {"from_attributes": True}


class MedicineResult(MedicineBase):
    """Single recommendation result with score breakdown."""
    score: float = Field(0.0, description="Overall recommendation score 0–1")
    score_composition: float = Field(0.0, description="Composition match score")
    score_semantic: float = Field(0.0, description="Semantic name similarity")
    match_reason: str = Field("", description="Human-readable match explanation")


class RecommendRequest(BaseModel):
    query: str = Field(..., min_length=2, max_length=200, description="Medicine name or symptom description")
    limit: int = Field(10, ge=1, le=50)
    include_discontinued: bool = False


class RecommendResponse(BaseModel):
    query: str
    query_type: str  # "medicine_name" | "symptom" | "salt"
    results: list[MedicineResult]
    total: int
    cached: bool = False


class HealthResponse(BaseModel):
    status: str
    db: bool
    redis: bool
    model_loaded: bool
