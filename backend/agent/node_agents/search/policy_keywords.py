"""공식 정책 키워드(청년정책 원천 데이터의 policy_keyword) 색인.

의미 검색만으로는 질문의 대상·목적과 맞는 정책이 수천 건 가운데 상위 후보에 들지 못할 때가 있다.
원천 데이터에는 정책마다 '출산'·'장기미취업청년' 같은 공식 키워드가 붙어 있으므로, 검색 계획이 고른 키워드와 태그가 맞는 정책을 후보 채널 하나로 더한다.
색인은 scripts/build_policy_keyword_index.py로 만든다. 파일이 없으면 채널을 쓰지 않는다.
"""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

INDEX_FILE = Path(__file__).resolve().parents[3] / 'config' / 'policy_keywords.json'
# 정책 대부분에 붙은 넓은 키워드는 후보를 좁히지 못해 채널에서 쓰지 않는다.
BROAD_SHARE = 0.12


@lru_cache(maxsize=1)
def _index() -> dict:
    try:
        data = json.loads(INDEX_FILE.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}
    if data.get('schema_version') != 1 or not isinstance(data.get('policies'), dict):
        return {}
    return data


def selective_keywords() -> list[str]:
    """채널에 쓸 만큼 좁은 공식 키워드(많이 붙은 순)."""
    data = _index()
    total = len(data.get('policies') or {})
    vocab = data.get('vocabulary') or {}
    return [k for k, n in vocab.items() if total and n / total <= BROAD_SHARE]


def policies_with(keywords) -> list[str]:
    """주어진 공식 키워드 중 하나라도 붙은 정책 ID. 공식 키워드가 아닌 단어는 무시한다."""
    wanted = set(keywords or ()) & set(selective_keywords())
    if not wanted:
        return []
    return sorted(pid for pid, words in _index()['policies'].items() if wanted & set(words))
