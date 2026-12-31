"""data/processed/youth_policy.json의 공식 정책 키워드(policy_keyword)를 배포용 색인으로 만든다.

배포 서버에는 저장소의 data/ 폴더가 없고 그래프에도 이 속성이 없어서, 정책 검색의
키워드 태그 채널이 쓸 정책 ID → 키워드 색인을 backend/config에 둔다(policy_identity.json과 같은 방식).
    python scripts/build_policy_keyword_index.py
"""
import collections
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / 'data' / 'processed' / 'youth_policy.json'
TARGET = ROOT / 'backend' / 'config' / 'policy_keywords.json'


def main():
    records = json.loads(SOURCE.read_text(encoding='utf-8-sig'))['records']
    index = {}
    for row in records:
        words = [w for w in (row.get('policy_keyword') or []) if isinstance(w, str) and w.strip()]
        if isinstance(row.get('policy_id'), str) and words:
            index[row['policy_id']] = sorted(set(words))
    counts = collections.Counter(w for words in index.values() for w in words)
    TARGET.write_text(json.dumps({'schema_version': 1, 'source': 'data/processed/youth_policy.json policy_keyword',
                                  'vocabulary': dict(counts.most_common()), 'policies': dict(sorted(index.items()))},
                                 ensure_ascii=False, separators=(',', ':')) + '\n', encoding='utf-8')
    print(f'{len(index)} policies, {len(counts)} keywords -> {TARGET}')


if __name__ == '__main__':
    main()
