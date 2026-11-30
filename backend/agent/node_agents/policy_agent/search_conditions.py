"""정책용 의미 검색어와 프로필 정량 필터를 분리한다. LLM/DB 호출 없음."""
from __future__ import annotations


def build_search_conditions(objective, profile, as_of, *, spec):
    basic = profile.get("basic_profile", {})
    # 검색 목적만 사용한다. 프로필 숫자/생년월일을 임베딩 문자열에 추가하지 않는다.
    return {
        "strategy": "vector_with_profile_filters", "semantic_query": spec.get("semantic_query"),
        "vector_index": "youth_policy_semantic_embedding", "vector_pool": 50, "vector_pool_max": 100,
        "as_of": as_of, "filters": {k: basic[k] for k in (
            "age", "region_sido", "region_sigungu") if basic.get(k) is not None},
        "age_filter_rule": "explicit_valid_limit_only",  # Y + 유효 경계, 0/누락은 확인 필요
        "region_filter_rule": "verified_region_mapping_only",  # 매핑·전국 적용 불명은 유지
        "application_filter_rule": "known_dates_only",  # 기간 미상은 제외하지 않음
        "unknown_values": "retain_for_review",
        "query_scope": spec["mode"], "explicit_filters": spec.get("filters", []), "sort": spec.get("sort", []),
        "group_by": "policy_id",
    }
