from app.services.scorer import merge_and_rank, rank_single_source
from app.models.schemas import MedicineResult


def _make_result(id: int, comp: float, sem: float) -> MedicineResult:
    return MedicineResult(
        id=id, name=f"Med {id}", score=0.0,
        score_composition=comp, score_semantic=sem,
        match_reason="test",
    )


class TestScorer:
    def test_merge_deduplicates(self):
        a = [_make_result(1, 0.9, 0.0), _make_result(2, 0.7, 0.0)]
        b = [_make_result(1, 0.0, 0.8), _make_result(3, 0.0, 0.6)]
        results = merge_and_rank(a, b, limit=10)
        ids = [r.id for r in results]
        assert len(ids) == len(set(ids)), "Duplicate ids in results"

    def test_merge_takes_max_scores(self):
        a = [_make_result(1, 0.9, 0.0)]
        b = [_make_result(1, 0.0, 0.8)]
        results = merge_and_rank(a, b, limit=5)
        med = next(r for r in results if r.id == 1)
        assert med.score_composition == 0.9
        assert med.score_semantic == 0.8

    def test_rank_respects_limit(self):
        results = [_make_result(i, 0.5, 0.5) for i in range(20)]
        ranked = rank_single_source(results, limit=5)
        assert len(ranked) == 5

    def test_higher_score_comes_first(self):
        a = [_make_result(1, 1.0, 0.0), _make_result(2, 0.3, 0.0)]
        ranked = rank_single_source(a, limit=10)
        assert ranked[0].id == 1
