import logging
from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.models.schemas import RecommendRequest, RecommendResponse, MedicineResult
from app.nlp.query_router import classify_query
from app.services import composition_service, symptom_service, scorer, cache

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api", tags=["recommend"])


@router.post("/recommend", response_model=RecommendResponse)
async def recommend(req: RecommendRequest, db: Session = Depends(get_db)):
    """
    Main recommendation endpoint.

    - Medicine name / brand → same-composition alternatives
    - Salt/ingredient name → all medicines with that ingredient
    - Symptom description → medicines used for those symptoms
    """
    # ── 1. Check Redis cache ──────────────────────────────────────────────────
    cached = cache.get_cached(req.query, req.limit, req.include_discontinued)
    if cached:
        cached["cached"] = True
        return RecommendResponse(**cached)

    # ── 2. Route query ────────────────────────────────────────────────────────
    query_type = classify_query(req.query)
    logger.info(f"Query: '{req.query}' → type: {query_type}")

    comp_results: list[MedicineResult] = []
    sem_results: list[MedicineResult] = []

    if query_type == "medicine_name":
        comp_results = composition_service.search_by_name(
            db, req.query, req.limit * 2, req.include_discontinued
        )
        sem_results = symptom_service.search_by_name_embedding(
            db, req.query, req.limit, req.include_discontinued
        )

    elif query_type == "salt":
        comp_results = composition_service.search_by_salt(
            db, req.query, req.limit * 2, req.include_discontinued
        )

    elif query_type == "symptom":
        sem_results = symptom_service.search_by_symptom(
            db, req.query, req.limit * 2, req.include_discontinued
        )

    # ── 3. Score & rank ───────────────────────────────────────────────────────
    if comp_results and sem_results:
        results = scorer.merge_and_rank(comp_results, sem_results, req.limit)
    elif comp_results:
        results = scorer.rank_single_source(comp_results, req.limit)
    else:
        results = scorer.rank_single_source(sem_results, req.limit)

    # ── 4. Build response ─────────────────────────────────────────────────────
    response_data = {
        "query": req.query,
        "query_type": query_type,
        "results": [r.model_dump() for r in results],
        "total": len(results),
        "cached": False,
    }

    # ── 5. Cache result ───────────────────────────────────────────────────────
    cache.set_cached(req.query, req.limit, req.include_discontinued, response_data)

    return RecommendResponse(**response_data)


@router.get("/search", response_model=RecommendResponse)
async def search(
    q: str = Query(..., min_length=2, max_length=200),
    limit: int = Query(10, ge=1, le=50),
    db: Session = Depends(get_db),
):
    """GET convenience endpoint — same logic as POST /recommend."""
    req = RecommendRequest(query=q, limit=limit)
    return await recommend(req, db)
