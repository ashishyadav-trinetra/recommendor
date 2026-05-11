"""
Semantic search service — pgvector cosine similarity.

Used for:
  - Symptom → medicine lookup
  - "More like this" medicine name search
"""
import logging
from sqlalchemy.orm import Session
from sqlalchemy import text
from app.nlp.embedder import encode
from app.models.schemas import MedicineResult

logger = logging.getLogger(__name__)


def search_by_name_embedding(
    db: Session,
    query: str,
    limit: int,
    include_discontinued: bool,
) -> list[MedicineResult]:
    """
    Encode query → vector, find nearest medicine names.
    Useful when trigram search returns weak results (novel spellings, etc.).
    """
    embedding = encode(query)
    disc_filter = "" if include_discontinued else "AND m.is_discontinued = FALSE"

    sql = text(f"""
        SELECT m.id, m.name, m.manufacturer, m.price, m.is_discontinued,
               m.medicine_type, m.pack_size, m.composition1, m.composition2,
               1 - (m.name_embedding <=> :embedding::vector) AS cosine_sim
        FROM medicines m
        WHERE m.name_embedding IS NOT NULL
        {disc_filter}
        ORDER BY m.name_embedding <=> :embedding::vector
        LIMIT :limit
    """)

    rows = db.execute(sql, {
        "embedding": str(embedding),
        "limit": limit,
    }).mappings().all()

    return [
        MedicineResult(
            id=r["id"],
            name=r["name"],
            manufacturer=r["manufacturer"],
            price=r["price"],
            is_discontinued=r["is_discontinued"],
            medicine_type=r["medicine_type"],
            pack_size=r["pack_size"],
            composition1=r["composition1"],
            composition2=r["composition2"],
            score=round(float(r["cosine_sim"]), 4),
            score_composition=0.0,
            score_semantic=round(float(r["cosine_sim"]), 4),
            match_reason="Semantic name similarity",
        )
        for r in rows
    ]


def search_by_symptom(
    db: Session,
    query: str,
    limit: int,
    include_discontinued: bool,
) -> list[MedicineResult]:
    """
    Encode symptom text → vector, search symptom_vectors table.
    Returns distinct medicines (one result per medicine, highest symptom score).
    """
    embedding = encode(query)
    disc_filter = "" if include_discontinued else "AND m.is_discontinued = FALSE"

    sql = text(f"""
        SELECT DISTINCT ON (m.id)
               m.id, m.name, m.manufacturer, m.price, m.is_discontinued,
               m.medicine_type, m.pack_size, m.composition1, m.composition2,
               1 - (sv.embedding <=> :embedding::vector) AS symptom_sim,
               sv.symptom_text
        FROM symptom_vectors sv
        JOIN medicines m ON sv.medicine_id = m.id
        WHERE m.id IS NOT NULL
        {disc_filter}
        ORDER BY m.id, sv.embedding <=> :embedding::vector
        LIMIT :limit
    """)

    rows = db.execute(sql, {
        "embedding": str(embedding),
        "limit": limit * 2,   # over-fetch, scorer will re-rank
    }).mappings().all()

    # Sort by symptom_sim descending, take top `limit`
    sorted_rows = sorted(rows, key=lambda r: r["symptom_sim"], reverse=True)[:limit]

    return [
        MedicineResult(
            id=r["id"],
            name=r["name"],
            manufacturer=r["manufacturer"],
            price=r["price"],
            is_discontinued=r["is_discontinued"],
            medicine_type=r["medicine_type"],
            pack_size=r["pack_size"],
            composition1=r["composition1"],
            composition2=r["composition2"],
            score=round(float(r["symptom_sim"]), 4),
            score_composition=0.0,
            score_semantic=round(float(r["symptom_sim"]), 4),
            match_reason=f"Used for: {r['symptom_text']}",
        )
        for r in sorted_rows
    ]
