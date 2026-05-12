"""
Scoring engine — merges results from composition + semantic services
and applies weighted ranking.

Score formula:
  final = W_comp  * composition_score
        + W_symp  * symptom_score
        + W_sem   * semantic_score

Weights come from .env (default: 0.50 / 0.30 / 0.20).

Deduplication: if a medicine appears in multiple sources, take the max
score from each dimension.
"""
from app.config import get_settings
from app.models.schemas import MedicineResult

settings = get_settings()


def merge_and_rank(
    composition_results: list[MedicineResult],
    semantic_results: list[MedicineResult],
    limit: int,
) -> list[MedicineResult]:
    """
    Merge two result lists, deduplicate by medicine id,
    compute weighted final score, return top-N sorted by score.
    """
    # Index by medicine id → keep max scores per dimension
    merged: dict[int, MedicineResult] = {}

    for r in composition_results:
        if r.id not in merged:
            merged[r.id] = r
        else:
            existing = merged[r.id]
            existing.score_composition = max(existing.score_composition, r.score_composition)

    for r in semantic_results:
        if r.id not in merged:
            merged[r.id] = r
        else:
            existing = merged[r.id]
            existing.score_semantic = max(existing.score_semantic, r.score_semantic)

    # Compute weighted final score
    for med in merged.values():
        med.score = round(
            settings.weight_composition * med.score_composition
            + settings.weight_semantic * med.score_semantic,
            4,
        )

    # Sort by final score descending, then by price ascending (generic preference)
    ranked = sorted(
        merged.values(),
        key=lambda m: (m.score, -(float(m.price or 9999))),
        reverse=True,
    )

    return ranked[:limit]


def rank_single_source(results: list[MedicineResult], limit: int) -> list[MedicineResult]:
    """When only one source is used, just cap and return sorted by score."""
    return sorted(results, key=lambda r: r.score, reverse=True)[:limit]
