"""
Composition service — SQL-based ingredient / brand name lookup.

Uses:
  1. Full-text search (tsvector) for fast medicine name lookup
  2. Trigram similarity for typo-tolerant fuzzy matching
  3. Exact composition match to find alternatives with same salts
"""
import logging
from sqlalchemy.orm import Session
from sqlalchemy import text
from app.models.schemas import MedicineResult

logger = logging.getLogger(__name__)


def search_by_name(db: Session, query: str, limit: int, include_discontinued: bool) -> list[MedicineResult]:
    """
    Find a medicine by name, then return medicines with the same composition.

    Flow:
      1. Find best-matching medicine (trigram similarity on name)
      2. Extract its composition salts
      3. Return all medicines sharing those salts, ranked by trigram score
    """
    disc_filter = "" if include_discontinued else "AND is_discontinued = FALSE"

    # Step 1: find the seed medicine
    seed_sql = text(f"""
        SELECT id, name, manufacturer, price, is_discontinued,
               medicine_type, pack_size, composition1, composition2,
               similarity(name, :query) AS sim
        FROM medicines
        WHERE similarity(name, :query) > 0.15
        {disc_filter}
        ORDER BY sim DESC
        LIMIT 1
    """)
    seed = db.execute(seed_sql, {"query": query}).mappings().first()

    if not seed:
        # Fallback: full-text search
        return _fulltext_search(db, query, limit, include_discontinued)

    # Step 2: build composition filter from seed salts
    results = _find_by_composition(db, seed, limit, include_discontinued)

    # Ensure seed medicine is in the results (rank it first)
    seed_ids = {r.id for r in results}
    if seed["id"] not in seed_ids:
        results.insert(0, _row_to_result(seed, 1.0, "Exact match", 1.0, 0.0))

    return results


def search_by_salt(db: Session, query: str, limit: int, include_discontinued: bool) -> list[MedicineResult]:
    """Find all medicines containing a specific salt/ingredient."""
    disc_filter = "" if include_discontinued else "AND is_discontinued = FALSE"

    sql = text(f"""
        SELECT id, name, manufacturer, price, is_discontinued,
               medicine_type, pack_size, composition1, composition2,
               similarity(composition1, :query) AS sim
        FROM medicines
        WHERE composition_ts @@ plainto_tsquery('english', :query)
           OR similarity(composition1, :query) > 0.2
        {disc_filter}
        ORDER BY sim DESC
        LIMIT :limit
    """)
    rows = db.execute(sql, {"query": query, "limit": limit}).mappings().all()
    return [_row_to_result(r, r["sim"], "Same ingredient", r["sim"], 0.0) for r in rows]


def _find_by_composition(db: Session, seed: dict, limit: int, include_discontinued: bool) -> list[MedicineResult]:
    """Return medicines that share at least one salt with the seed."""
    disc_filter = "" if include_discontinued else "AND is_discontinued = FALSE"

    # Extract the core salt name (strip dosage like "500mg")
    comp1 = _extract_salt_name(seed["composition1"] or "")
    comp2 = _extract_salt_name(seed["composition2"] or "")

    if not comp1:
        return []

    # Build a tsquery from salts
    tsquery_parts = [f"'{comp1}'"  ]
    if comp2:
        tsquery_parts.append(f"'{comp2}'")
    tsquery = " | ".join(tsquery_parts)

    sql = text(f"""
        SELECT id, name, manufacturer, price, is_discontinued,
               medicine_type, pack_size, composition1, composition2,
               -- Composition similarity score
               GREATEST(
                   COALESCE(similarity(composition1, :comp1), 0),
                   COALESCE(similarity(composition1, :comp2), 0)
               ) AS comp_sim,
               -- Name trigram score (for tiebreaking)
               similarity(name, :seed_name) AS name_sim
        FROM medicines
        WHERE composition_ts @@ to_tsquery('english', :tsquery)
        {disc_filter}
        ORDER BY comp_sim DESC, price ASC NULLS LAST
        LIMIT :limit
    """)

    rows = db.execute(sql, {
        "comp1": comp1,
        "comp2": comp2 or comp1,
        "seed_name": seed["name"],
        "tsquery": tsquery,
        "limit": limit,
    }).mappings().all()

    return [
        _row_to_result(
            r,
            score=min(r["comp_sim"] * 1.2, 1.0),  # boost composition match
            reason=f"Same salt: {comp1}" + (f" + {comp2}" if comp2 else ""),
            comp_score=r["comp_sim"],
            sem_score=r["name_sim"] or 0.0,
        )
        for r in rows
    ]


def _fulltext_search(db: Session, query: str, limit: int, include_discontinued: bool) -> list[MedicineResult]:
    disc_filter = "" if include_discontinued else "AND is_discontinued = FALSE"
    sql = text(f"""
        SELECT id, name, manufacturer, price, is_discontinued,
               medicine_type, pack_size, composition1, composition2,
               ts_rank(name_ts, plainto_tsquery('english', :query)) AS rank
        FROM medicines
        WHERE name_ts @@ plainto_tsquery('english', :query)
        {disc_filter}
        ORDER BY rank DESC
        LIMIT :limit
    """)
    rows = db.execute(sql, {"query": query, "limit": limit}).mappings().all()
    return [_row_to_result(r, r["rank"], "Name match", 0.0, r["rank"]) for r in rows]


def _extract_salt_name(composition: str) -> str:
    """
    "Amoxycillin  (500mg)" → "Amoxycillin"
    Strips dosage info, extra spaces, and parentheses.
    """
    import re
    if not composition:
        return ""
    # Remove dosage in parens
    name = re.sub(r"\(.*?\)", "", composition)
    # Remove numeric dose like 500mg
    name = re.sub(r"\d+(\.\d+)?\s*(mg|mcg|g|ml|iu)\b", "", name, flags=re.IGNORECASE)
    return name.strip().title()


def _row_to_result(row, score: float, reason: str, comp_score: float, sem_score: float) -> MedicineResult:
    return MedicineResult(
        id=row["id"],
        name=row["name"],
        manufacturer=row.get("manufacturer"),
        price=row.get("price"),
        is_discontinued=row.get("is_discontinued", False),
        medicine_type=row.get("medicine_type"),
        pack_size=row.get("pack_size"),
        composition1=row.get("composition1"),
        composition2=row.get("composition2"),
        score=round(float(score), 4),
        score_composition=round(float(comp_score), 4),
        score_semantic=round(float(sem_score), 4),
        match_reason=reason,
    )
