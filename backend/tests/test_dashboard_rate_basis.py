"""화면 계산 정보는 후보 계산이 기본금리·최고금리 중 무엇을 썼는지 싣는다."""

from agent.nodes.dashboard_builder import _candidate_rate_basis


def _evidence(*provenance):
    return {"provenance": list(provenance)}


def test_single_candidate_rate_basis_is_reported():
    assert _candidate_rate_basis(_evidence({"field": "a", "candidate_ref": "t/r/c1", "rate_basis": "max_rate"},
                                           {"field": "b", "quote": "30만 원"})) == "max_rate"
    assert _candidate_rate_basis(_evidence({"field": "a", "candidate_ref": "t/r/c1", "rate_basis": "base_rate"})) == "base_rate"


def test_mixed_missing_or_loan_basis_is_not_reported():
    mixed = _evidence({"candidate_ref": "t/r/c1", "rate_basis": "base_rate"},
                      {"candidate_ref": "t/r/c2", "rate_basis": "max_rate"})
    assert _candidate_rate_basis(mixed) is None
    assert _candidate_rate_basis(_evidence({"field": "a", "quote": "5%"})) is None
    assert _candidate_rate_basis(_evidence({"candidate_ref": "t/r/loan", "rate_basis": "min_rate"})) is None
