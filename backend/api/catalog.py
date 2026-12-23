"""금융상품·청년정책 조회 API (정보 화면·시뮬레이션 금리 불러오기용, Neo4j 읽기 전용)."""
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query

from api.auth import get_current_user
import logging

from api.catalog_data import POLICY_QUERY, PRODUCT_QUERY, CatalogCache, assess_policy

router = APIRouter(prefix="/api/catalog", tags=["Catalog"])


def _load_rows():
    # 상담 검색과 같은 Neo4j 연결을 읽기 전용으로 재사용한다. 검색 로직은 사용하지 않는다.
    from agent.node_agents.search.neo4j_searcher import default_searcher
    searcher = default_searcher()
    return searcher._run(PRODUCT_QUERY), searcher._run(POLICY_QUERY)


cache = CatalogCache(_load_rows)
logger = logging.getLogger(__name__)


def _basic_profile(user_id: str) -> dict | None:
    """자격 비교용 기본 프로필(읽기 전용). 읽지 못하면 None — 비교 행은 '정보 없음'으로 표시된다."""
    from sqlalchemy import select
    from services.database import SessionLocal
    from agent.profile.profile_approval_service import basic_profiles
    try:
        with SessionLocal() as db:
            row = db.execute(select(basic_profiles()).where(basic_profiles().c.user_id == user_id)).mappings().one_or_none()
        return dict(row) if row else None
    except Exception:
        logger.warning("catalog eligibility: basic profile unavailable", exc_info=True)
        return None


def _catalog():
    try:
        return cache.get()
    except Exception:
        # 내부 연결 정보나 쿼리 오류 원문은 노출하지 않는다.
        raise HTTPException(status_code=503, detail="금융 정보를 불러오지 못했습니다. 잠시 후 다시 시도해 주세요.") from None


@router.get("/items")
def list_items(
    category: Literal["all", "saving", "deposit", "loan", "policy"] = "all",
    q: str = Query(default="", max_length=100),
    open_only: bool = False,
    page: int = Query(default=1, ge=1, le=10_000),
    size: int = Query(default=12, ge=1, le=50),
    current_user: dict = Depends(get_current_user),
):
    catalog = _catalog()
    matched, counts = catalog.search(category, q, open_only)
    start = (page - 1) * size
    return {
        "items": [e["item"] for e in matched[start:start + size]],
        "total": len(matched),
        "page": page,
        "size": size,
        "counts": counts,
        "as_of": catalog.today,
        "disclosure": catalog.disclosure_month,
    }


@router.get("/items/{item_id:path}")
def get_item(item_id: str, current_user: dict = Depends(get_current_user)):
    catalog = _catalog()
    entry = catalog.by_id.get(item_id)
    if entry is None:
        raise HTTPException(status_code=404, detail="해당 상품·정책을 찾지 못했습니다.")
    item = entry["item"]
    related = [e["item"] for e in catalog.entries
               if e["item"]["category"] == item["category"] and e["item"]["id"] != item_id][:5]
    eligibility = None
    if item["category"] == "policy":
        eligibility = assess_policy(entry.get("policy_rule"), _basic_profile(current_user["user_id"]), catalog.today)
    return {
        "item": item,
        "rate_options": entry.get("rate_options") or [],
        "policy_rule": entry.get("policy_rule"),
        "eligibility": eligibility,
        "related": related,
    }


@router.get("/rate-options")
def list_rate_options(
    kind: Literal["saving", "deposit"] = "saving",
    term: int = Query(default=12, ge=1, le=120),
    limit: int = Query(default=12, ge=1, le=50),
    current_user: dict = Depends(get_current_user),
):
    return {"options": _catalog().rate_options(kind, term, limit)}
