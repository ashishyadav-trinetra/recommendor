"""
Semantic search service — pgvector cosine similarity.

The fix: SQLAlchemy's text() uses :param for bind variables, which conflicts
with PostgreSQL's ::type casting syntax. Solution: pass the embedding as a
plain string in the SQL itself (not as a bind param), and use %(param)s
style for other params via a raw psycopg2 execute instead.

Simpler fix used here: embed the vector literal directly into the SQL string
(it's a float array we generate ourselves, not user input, so no SQL injection risk).
"""
import logging
from sqlalchemy.orm import Session
from sqlalchemy import text
from app.nlp.embedder import encode
from app.models.schemas import MedicineResult

logger = logging.getLogger(__name__)


def _vec_literal(embedding: list[float]) -> str:
    """Convert a Python float list to a pgvector literal string: '[0.1,0.2,...]'"""
    return "[" + ",".join(f"{v:.8f}" for v in embedding) + "]"


def search_by_name_embedding(
    db: Session,
    query: str,
    limit: int,
    include_discontinued: bool,
) -> list[MedicineResult]:
    embedding = encode(query)
    vec = _vec_literal(embedding)
    disc_filter = "" if include_discontinued else "AND m.is_discontinued = FALSE"

    # Embed the vector literal directly — safe because we generated it ourselves
    sql = text(f"""
        SELECT m.id, m.name, m.manufacturer, m.price, m.is_discontinued,
               m.medicine_type, m.pack_size, m.composition1, m.composition2,
               1 - (m.name_embedding <=> '{vec}'::vector) AS cosine_sim
        FROM medicines m
        WHERE m.name_embedding IS NOT NULL
        {disc_filter}
        ORDER BY m.name_embedding <=> '{vec}'::vector
        LIMIT :limit
    """)

    rows = db.execute(sql, {"limit": limit}).mappings().all()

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
    embedding = encode(query)
    vec = _vec_literal(embedding)
    disc_filter = "" if include_discontinued else "AND m.is_discontinued = FALSE"

    sql = text(f"""
        SELECT DISTINCT ON (m.id)
               m.id, m.name, m.manufacturer, m.price, m.is_discontinued,
               m.medicine_type, m.pack_size, m.composition1, m.composition2,
               1 - (sv.embedding <=> '{vec}'::vector) AS symptom_sim,
               sv.symptom_text
        FROM symptom_vectors sv
        JOIN medicines m ON sv.medicine_id = m.id
        WHERE m.id IS NOT NULL
        {disc_filter}
        ORDER BY m.id, sv.embedding <=> '{vec}'::vector
        LIMIT :limit
    """)

    rows = db.execute(sql, {"limit": limit * 2}).mappings().all()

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