# Neo4j 데이터 적재 스크립트 구현 및 검증

## 1. 구현 목적과 범위

청년 금융상담 서비스에서 금융상품의 가입 조건과 금리, 청년정책의 신청 조건과 지원 내용을 조회할 수 있도록 정제 JSON을 Neo4j 그래프로 적재했습니다. 정기예금·적금·전세자금대출의 상품, 공시, 금리 옵션과 청년정책의 혜택, 적용 지역, 운영기관을 연결했습니다. 주요 속성의 근거는 `Evidence`로 연결했고, 청년정책에는 벡터 검색용 임베딩을 등록했습니다.

## 2. 스크립트별 역할과 처리 흐름

| 구현 파일 | 역할 |
| --- | --- |
| [`neo4j_ingest.py`](#source-ingest) | 정제 JSON을 검사하고 기관, 금융상품, 청년정책을 순서대로 적재합니다. 적재 후 유형별 건수를 비교합니다. |
| [스키마 Cypher](#source-schema) · [적재 Cypher](#source-load) | ID와 코드의 고유성 제약 9개와 금융상품명 인덱스를 정의합니다. 적재 스크립트는 Cypher의 기관·상품·정책 쿼리에 입력 행을 전달해 노드와 관계를 생성합니다. |
| [`embed_youth_policy.py`](#source-embed-generate) · [`neo4j_embed_policies.py`](#source-embed-load) | 정책 텍스트의 임베딩을 생성하고, 정책 ID로 `YouthPolicy` 노드에 등록합니다. |
| [`neo4j_verify_full.py`](#source-verify) | 정제 JSON과 AuraDB 결과를 읽기 전용으로 전수 대조하고 검증 결과를 JSON으로 기록합니다. |

### 입력 데이터

`data/processed`의 정제 JSON 7개를 사용합니다. 각 파일은 `records` 배열에 레코드를 저장합니다. [정제 데이터 파일 목록](#source-data)

| 데이터 | 입력 파일 |
| --- | --- |
| 정기예금 | `deposit_products.json`, `deposit_rates.json` |
| 적금 | `savings_products.json`, `savings_rates.json` |
| 전세자금대출 | `loan_products.json`, `loan_rates.json` |
| 청년정책 | `youth_policy.json` |

### 그래프 변환과 적재

1. **입력 검사 및 변환** — `prepare()`가 필수 ID·날짜·금리 유형과 기간 등을 검사합니다. 상품과 금리를 상품 ID·공시월로 연결하고, 정책의 지원 내용을 `Benefit`에 매핑합니다. 중복 ID나 대응하는 공시가 없는 금리 옵션을 발견하면 실행을 중단합니다. [입력 변환 코드](#code-input)
2. **ID 생성** — 공시 ID는 `{product_id}:{disclosure_month}`입니다. 금리 옵션 ID는 공시 ID 뒤에 예금은 `금리유형:기간`, 적금은 `금리유형:기간:저축유형`, 대출은 `금리유형:상환유형`을 붙입니다. 정책 혜택 ID는 `{policy_id}:001`입니다.
3. **배치 적재** — `run()`은 대상 DB의 고유성 제약을 확인한 뒤 기관 → 금융상품 → 청년정책 순으로 적재합니다. 기본 배치 크기는 60건입니다. Cypher의 `MERGE`는 노드를 ID로, 관계를 시작·끝 노드와 관계 유형으로 찾습니다. 기존 항목을 재사용하거나 새로 생성하고, 요청한 행 수와 처리 건수가 일치하는지 확인합니다. [배치 적재 코드](#code-batch)

| 주요 연결 | 조회할 수 있는 정보 |
| --- | --- |
| `FinancialProduct` → `HAS_DISCLOSURE` → `ProductDisclosure` → `HAS_RATE_OPTION` → `RateOption` | 상품의 공시월별 금리 |
| `FinancialProduct` → `OFFERED_BY` → `Institution` | 상품 제공 기관 |
| `YouthPolicy` → `HAS_BENEFIT` → `Benefit`, `APPLIES_TO` → `Region`, `OPERATED_BY` → `Institution` | 정책 혜택, 적용 지역, 운영기관 |
| `FinancialProduct`·`RateOption`·`YouthPolicy`·`Benefit` → `SUPPORTED_BY` → `Evidence` | 주요 속성의 정제 파일명, JSON 내 위치, 근거 값 |

예를 들어 WON플러스예금의 2026년 10월 공시에서 12개월 단리 기본금리는 3.60%입니다. 해당 `RateOption`에 연결되는 `Evidence`의 `source_file`은 `data/processed/deposit_rates.json`이고, `source_locator`는 `/records/3/base_rate`입니다. [정제 예금 금리 레코드](#source-deposit-rate)

### 청년정책 임베딩 등록

임베딩 생성 스크립트는 정책명·설명·지원 내용으로 입력 텍스트를 구성하고, 텍스트 해시와 `text-embedding-3-small`의 1,536차원 벡터를 저장합니다. 적재 스크립트는 임베딩 파일과 DB의 정책 ID 집합이 일치하는지 확인하고, 임베딩이 비어 있는 노드에 벡터를 등록합니다. 1,536차원 코사인 인덱스가 `ONLINE` 상태인지와 예시 벡터로 해당 정책을 검색할 수 있는지 확인합니다.

## 3. 검증 방법과 결과

검증 기준은 커밋 `337ae84`의 코드와 정제 JSON입니다.

2026년 11월 30일에 `neo4j_verify_full.py`로 팀 AuraDB를 읽기 전용으로 조회해 저장소의 정제 JSON과 전수 대조했습니다. 노드 라벨별·관계 유형별 건수에 더해 적재 대상의 ID·관리 속성·관계 및 `Evidence`를 확인했습니다. 정책 텍스트에서 다시 계산한 임베딩 해시와 DB의 해시를 비교하고 벡터 차원·영벡터·인덱스 상태도 확인했습니다. 건수는 `neo4j_ingest.py --mode verify`로도 확인할 수 있습니다.

| 검증 항목 | 결과 |
| --- | --- |
| 노드와 관계 | 노드 52,932개, 관계 262,212개. 모든 라벨·관계 유형에서 기대 건수와 일치 |
| 주요 데이터 | 금융상품 830건, 금리 옵션 4,453건, 청년정책 4,018건 |
| 고유성 제약 | 필수 제약 9개 확인 |
| 적재 대상 데이터 및 Evidence | 누락·초과·중복·불일치 0건. Evidence 37,922건의 근거 값·정제 파일 경로·연결 대상 대조 |
| 청년정책 임베딩 | 4,018건 등록. 해시 불일치와 영벡터 0건. 벡터 인덱스 `ONLINE` |

전수 검증 결과는 `"passed": true`입니다. 정제본에 운영기관 코드가 비어 있는 정책 2,502건은 검증 JSON의 `source_coverage_notes`에 기록했습니다. 해당 정책에는 `OPERATED_BY` 관계가 생성되지 않습니다. [2026년 11월 30일 검증 결과 JSON](#source-validation-report)

### JSON·S-P-O 및 온톨로지 정합성 검증 (2026-12-03)

- 검증 스크립트: `scripts/neo4j_verify_json_spo.py`
- 검증 결과: `docs/neo4j/json-spo-2026-12-03.json`
- 전체 상태: **PASS**
- JSON 필수 속성·자료형·식별키 검증: **PASS**
- 대표 S-P-O 트리플 11개 검증: **PASS**
- 온톨로지 관계 정합성: **PASS**
- 누락된 관계 패턴: **0건**

기존 온톨로지 정의에서 누락된
`FinancialProduct → SUPPORTED_BY → Evidence`
관계를 `ontology/ontology_relations.csv`에 추가한 후 재검증했다.

본 검증은 정제 JSON의 구조 및 대표 S-P-O 관계의 정합성을
확인한 결과이며, 전체 그래프 관계의 의미 정확성을
전수 평가한 결과는 아니다.

### 그래프 검색기 통합 테스트 재검증 (2026-12-03)

기존에 구현된 `neo4j_searcher.py`와 통합 테스트 코드를 사용하여 실제 Neo4j 환경에서 검색 기능을 재검증했다.

| 테스트 | 결과 |
|---|---|
| CQ-01 예금 금리 및 Evidence 검색 | PASS |
| CQ-02 적금 금리 및 Evidence 검색 | PASS |
| CQ-03 대출 금리 및 Evidence 검색 | PASS |
| CQ-04 청년정책 신청기간 검색 | PASS |
| 청년정책 벡터 검색 및 Evidence 반환 | PASS |
| 적금 추천 검색 | PASS |

**검증 결과: 6개 테스트 모두 통과 (6/6).**

기존 검색기 및 테스트 코드를 변경하지 않고 실제 DB 연결을 통해 재검증했다. 본 결과는 대표 테스트 사례에 대한 것으로, 전체 사용자 질문의 검색 정확도나 최종 Agent 답변 품질을 보장하지 않는다.

## 4. 재현 방법

### 실행 환경과 접속 설정

명령은 팀 저장소 루트에서 PowerShell로 실행합니다. Python 3.12를 기준으로 하며, Windows에서 AuraDB에 접속할 때는 `curl.exe`가 필요합니다. 접속 파일은 저장소 밖에 두고 `NEO4J_URI`, `NEO4J_USERNAME`, `NEO4J_PASSWORD`를 `이름=값` 형식으로 한 줄씩 설정합니다. `NEO4J_URI`에는 Aura에서 발급된 `neo4j+s://` URI를 사용합니다. `NEO4J_DATABASE`를 생략하면 `neo4j`로 접속합니다.

```powershell
$neo4jCredentials = "$env:USERPROFILE\neo4j-aura-credentials.txt"
```

### 그래프 적재

`dry-run`은 DB 접속 없이 입력과 예상 건수를 확인합니다. `probe`는 읽기 전용으로 대상 DB와 현재 건수를 조회합니다. `probe` 출력의 `target`이 의도한 DB인지 확인합니다.

```powershell
python scripts/neo4j_ingest.py --data-dir data/processed --mode dry-run
python scripts/neo4j_ingest.py --data-dir data/processed --credentials $neo4jCredentials --mode probe
```

새 DB에는 Neo4j Browser에서 스키마 Cypher 파일의 각 문을 실행한 뒤 `load`로 적재합니다. `verify`가 출력하는 건수는 DB 전체를 기준으로 합니다. 지정 ID 30건의 샘플 검증은 샘플 전용 DB에서 각 명령에 `--sample`을 붙여 실행합니다. 배치 크기는 `--batch-size`로 조정할 수 있습니다.

```powershell
python scripts/neo4j_ingest.py --data-dir data/processed --credentials $neo4jCredentials --mode load
python scripts/neo4j_ingest.py --data-dir data/processed --credentials $neo4jCredentials --mode verify
```

### 배치 재시도와 복구

일시적인 통신 오류, HTTP 429·503 등 지정된 상태, Neo4j의 `TransientError`에는 같은 요청을 다시 보냅니다. 기본값은 최초 요청 이후 최대 3회 재시도이며, 1초 → 2초 → 4초로 대기합니다. `--max-retries 0`으로 재시도를 끌 수 있습니다. 인증 실패, Cypher 문법 오류, 고유성 제약 미충족, 처리 건수 불일치는 원인을 확인할 수 있도록 즉시 중단합니다.

배치가 끝까지 실패하면 실패 유형과 해당 그룹의 1부터 시작하는 행 범위가 표준 오류에 기록되고 종료 코드가 0이 아닌 값으로 반환됩니다. 앞서 성공한 배치는 유지됩니다. 실패 원인을 해결한 뒤 같은 DB에서 **같은 정제 JSON과 같은 적재 범위**로 `load`를 다시 실행합니다. 노드와 관계는 고정 식별자를 기준으로 `MERGE`하므로, 이미 커밋된 배치도 단일 적재 작업에서 중복 생성 없이 다시 처리할 수 있습니다. 한 대상에 여러 적재 작업을 동시에 실행하지 않습니다.

커밋 후 응답 유실이 발생하면 `write counters`에 첫 실행의 쓰기 건수가 빠질 수 있습니다. 복구 결과는 `verify`의 노드·관계 건수와 전수 검증 도구의 ID·속성·관계 대조로 확인합니다. 운영 전에는 분리된 검증 DB에서 배치 중 연결을 일시적으로 끊는 경우와 연결 복구 없이 재시도 한도를 소진하는 경우를 각각 검증합니다.

### 정책 임베딩 등록

기존 임베딩 JSON이 있으면 `$embeddedPolicies`에 실제 경로를 넣습니다. 새 벡터를 생성하려면 팀 백엔드 Python 환경과 `OPENAI_API_KEY`를 준비합니다. 생성 스크립트는 캐시에 없는 정책 텍스트에 대해 OpenAI API를 호출합니다.

```powershell
$embeddedPolicies = "$env:USERPROFILE\youth_policy_embedded.json"
$embeddingCache = "$env:USERPROFILE\youth_policy_embeddings.db"

# 임베딩 결과가 없을 때 실행
python scripts/embed_youth_policy.py --input data/processed/youth_policy.json --output $embeddedPolicies --cache $embeddingCache
```

```powershell
python scripts/neo4j_embed_policies.py --input $embeddedPolicies --mode dry-run
python scripts/neo4j_embed_policies.py --input $embeddedPolicies --credentials $neo4jCredentials --mode check
python scripts/neo4j_embed_policies.py --input $embeddedPolicies --credentials $neo4jCredentials --mode load
```

### 전수 검증

이미 적재된 팀 AuraDB를 확인할 때는 접속 파일을 설정한 뒤 아래 읽기 전용 명령을 실행합니다. 화면의 `passed True`와 새 결과 JSON의 `"passed": true`를 확인합니다.

```powershell
$validationReport = Join-Path $env:TEMP "neo4j-validation-$(Get-Date -Format 'yyyyMMdd-HHmmss').json"
python scripts/neo4j_verify_full.py --data-dir data/processed --credentials $neo4jCredentials --report $validationReport
```

### 실패 시 확인할 곳

| 증상 | 확인할 내용 |
| --- | --- |
| `Missing required uniqueness constraints` | 대상 DB가 맞는지 확인하고 스키마 파일을 적용합니다. |
| `Graph counts differ from the processed data for this scope` | 대상 DB, 정제 JSON 버전, `--sample` 사용 여부를 확인합니다. 같은 DB의 다른 노드·관계도 집계에 포함됩니다. |
| 배치 적재 중단 | 앞선 배치가 이미 반영됐을 수 있습니다. 실패 원인을 해결한 뒤 같은 데이터로 재실행합니다. 입력에서 빠진 기존 노드·관계는 DB에 남습니다. |
| 정책 ID 또는 임베딩 메타데이터 불일치 | 임베딩 파일이 같은 버전의 `youth_policy.json`에서 생성됐는지 확인합니다. 기존 임베딩의 모델·해시·차원이 다르면 스크립트가 중단되므로 대상 DB의 데이터를 확인한 뒤 교체 범위를 결정합니다. |

## 부록. 코드와 검증 근거

원본 저장소는 `encore-ai-campus/mle-01-final-team1`이며 기준 커밋은 `337ae846f42111c785d394cb800d15e97ec05609`입니다. 구현 파일 링크로 이동한 뒤 **전체 코드 펼치기**를 누르면 원본을 볼 수 있습니다.

<a id="code-input" name="code-input"></a>

### 입력 변환 코드

`prepare()`에서 상품을 준비하면서 같은 공시 ID의 금리 옵션을 연결합니다. 공시와 연결되지 않은 금리 옵션이 남아 있으면 실행을 중단합니다. [전체 적재 코드](#source-ingest)

```python
            products.append({
                "id": product_id, "idx": idx, "dataset": kind, "institution_id": institution_id,
                "disclosure_id": disclosure_id, "product_type_name": type_name,
                "props": values, "join_method_json": json.dumps(channels, ensure_ascii=False, separators=(",", ":")),
                "disclosure": disclosure, "rates": rates.pop(disclosure_id, []),
            })
            kinds_loaded.add(kind)
            relationships["SUPPORTED_BY"] += len(props(row, PRODUCT_EVIDENCE))
        if rates:
            raise ValueError(f"Rate options without matching disclosures: {kind}, {len(rates)}")
```

<a id="code-batch" name="code-batch"></a>

### 배치 적재 코드

`run()`에서 고유성 제약을 확인하고, 기관·상품·정책 데이터를 잘라 Cypher 쿼리에 전달합니다. [전체 적재 코드](#source-ingest)

```python
def run(api, data, batch_size):
    schema, _ = api.query("SHOW CONSTRAINTS YIELD type, labelsOrTypes, properties RETURN type, labelsOrTypes, properties")
    unique = {
        (labels[0], props_[0]) for kind, labels, props_ in schema
        if kind in {"UNIQUENESS", "NODE_PROPERTY_UNIQUENESS"} and len(labels) == len(props_) == 1
    }
    missing = set(KEYS.items()) - unique
    if missing:
        raise RuntimeError(f"Missing required uniqueness constraints: {sorted(missing)}")

    totals = Counter()
    groups = (data.institutions, data.products, data.policies)
    for kind, rows, query in zip(("institutions", "products", "policies"), groups, load_queries(), strict=True):
        for offset in range(0, len(rows), batch_size):
            batch = rows[offset:offset + batch_size]
            values, counters = api.query(query, {"rows": batch})
            if values[0][0] != len(batch):
                raise RuntimeError(f"Incomplete {kind} batch starting at row {offset}")
            totals.update({key: counters.get(key, 0) for key in ("nodesCreated", "relationshipsCreated")})
            if offset + len(batch) == len(rows) or (offset // batch_size + 1) % 10 == 0:
                print(f"{kind}: {offset + len(batch)}/{len(rows)}", flush=True)
    return totals
```

### 구현 파일 원본

<a id="source-ingest" name="source-ingest"></a>

#### `neo4j_ingest.py`

저장소 경로는 `scripts/neo4j_ingest.py`입니다.

<details>
<summary>전체 코드 펼치기</summary>

```python
"""Load the validated sample or all processed catalog data into Neo4j."""

import argparse
import base64
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlsplit
from urllib.request import Request, urlopen


HERE = Path(__file__).resolve().parent
TEMPLATE = HERE / "neo4j_sample_30_load.cypher"
TYPES = {"deposit": "정기예금", "savings": "적금", "loan": "전세자금대출"}
PRODUCT_EVIDENCE = (
    "join_method", "special_condition", "min_subscription_amount_krw", "additional_note", "eligible_member",
)
RATE_EVIDENCE = ("base_rate", "min_rate", "max_rate", "average_rate")
POLICY_EVIDENCE = (
    "application_period", "application_start_date", "application_end_date",
    "application_method", "min_age", "max_age", "income_condition_note", "application_url",
)
DISCLOSURE_FIELDS = (
    "product_id", "disclosure_month", "disclosure_start_date", "disclosure_end_date", "disclosure_end_date_status",
)
RATE_FIELDS = (
    "rate_type_code", "rate_type", "saving_type_code", "saving_type", "repayment_type_code",
    "repayment_type", "term_months", "average_rate_status", *RATE_EVIDENCE,
)
KEYS = {
    "FinancialProduct": "product_id", "ProductDisclosure": "disclosure_id", "RateOption": "rate_option_id",
    "ProductType": "product_type_code", "Institution": "institution_id", "YouthPolicy": "policy_id",
    "Benefit": "benefit_id", "Region": "region_code", "Evidence": "evidence_id",
}


@dataclass
class ImportData:
    institutions: list
    products: list
    policies: list
    nodes: dict
    relationships: dict
    name_conflicts: list


def read_rows(folder, name):
    return json.loads((folder / f"{name}.json").read_text(encoding="utf-8-sig"))["records"]


def props(row, fields):
    return {key: row[key] for key in fields if row.get(key) is not None}


def require_id(value, label):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"Missing or invalid {label}")
    return value


def verify_dates(values, *keys):
    for key in keys:
        if key in values:
            date.fromisoformat(values[key])


def prepare(folder, sample):
    template = TEMPLATE.read_text(encoding="utf-8")
    selected = set(re.findall(r'\{id: "([^"]+)", idx: \d+', template)) if sample else None
    if sample and len(selected) != 30:
        raise ValueError("Expected the 30 existing sample IDs")

    products, policies = [], []
    rates_seen, product_ids, policy_ids, region_codes = set(), set(), set(), set()
    institution_types, institution_names = {}, defaultdict(set)
    relationships = Counter()
    kinds_loaded = set()

    def remember_institution(identifier, name, kind):
        require_id(identifier, "institution_id")
        if institution_types.setdefault(identifier, kind) != kind:
            raise ValueError(f"Institution code belongs to two domains: {identifier}")
        if name:
            institution_names[identifier].add(name)

    for kind, type_name in TYPES.items():
        rates = defaultdict(list)
        for idx, row in enumerate(read_rows(folder, f"{kind}_rates")):
            product_id = require_id(row["product_id"], "rate product_id")
            if selected is not None and product_id not in selected:
                continue
            disclosure_id = f'{product_id}:{row["disclosure_month"]}'
            code = require_id(row["rate_type_code"], "rate_type_code")
            if kind == "loan":
                suffix = f'{code}:{require_id(row["repayment_type_code"], "repayment_type_code")}'
            else:
                term = row["term_months"]
                if type(term) is not int or term <= 0:
                    raise ValueError(f"Invalid rate term for {product_id}")
                suffix = f"{code}:{term}"
                if kind == "savings":
                    suffix += f':{require_id(row["saving_type_code"], "saving_type_code")}'
            rate_id = f"{disclosure_id}:{suffix}"
            if rate_id in rates_seen:
                raise ValueError(f"Duplicate rate option ID: {rate_id}")
            rates_seen.add(rate_id)
            values = props(row, RATE_FIELDS)
            values.update({key + "_basis": value for key, value in row["rate_basis"].items() if value is not None})
            relationships["SUPPORTED_BY"] += len(props(row, RATE_EVIDENCE))
            rates[disclosure_id].append({"rate_id": rate_id, "idx": idx, "props": values})

        for idx, row in enumerate(read_rows(folder, f"{kind}_products")):
            product_id = require_id(row["product_id"], "product_id")
            if selected is not None and product_id not in selected:
                continue
            if product_id in product_ids:
                raise ValueError(f"Duplicate product ID: {product_id}")
            product_ids.add(product_id)
            month = row["disclosure_month"]
            if not re.fullmatch(r"\d{6}", month):
                raise ValueError(f"Invalid disclosure month: {product_id}")
            disclosure_id = f"{product_id}:{month}"
            disclosure = props(row, DISCLOSURE_FIELDS)
            verify_dates(disclosure, "disclosure_start_date", "disclosure_end_date")
            values = props(row, ("product_name", "product_code", "join_restriction_code", *PRODUCT_EVIDENCE))
            channels = values.get("join_method")
            if channels is not None and (
                not isinstance(channels, list) or not all(isinstance(channel, str) for channel in channels)
            ):
                raise ValueError(f"Invalid join_method for {product_id}")
            institution_id = row["institution_id"]
            remember_institution(institution_id, row.get("institution_name"), "financial")
            products.append({
                "id": product_id, "idx": idx, "dataset": kind, "institution_id": institution_id,
                "disclosure_id": disclosure_id, "product_type_name": type_name,
                "props": values, "join_method_json": json.dumps(channels, ensure_ascii=False, separators=(",", ":")),
                "disclosure": disclosure, "rates": rates.pop(disclosure_id, []),
            })
            kinds_loaded.add(kind)
            relationships["SUPPORTED_BY"] += len(props(row, PRODUCT_EVIDENCE))
        if rates:
            raise ValueError(f"Rate options without matching disclosures: {kind}, {len(rates)}")

    for idx, row in enumerate(read_rows(folder, "youth_policy")):
        policy_id = require_id(row["policy_id"], "policy_id")
        if selected is not None and policy_id not in selected:
            continue
        if policy_id in policy_ids:
            raise ValueError(f"Duplicate policy ID: {policy_id}")
        policy_ids.add(policy_id)
        values = props(row, ("policy_name", "policy_description", "application_period_status", "age_limit_flag", *POLICY_EVIDENCE))
        verify_dates(values, "application_start_date", "application_end_date")
        codes = list(dict.fromkeys(require_id(code, "region_code") for code in row.get("region_code") or []))
        region_codes.update(codes)
        relationships["APPLIES_TO"] += len(codes)
        institution_id = row.get("operating_institution_id") or None
        if institution_id is not None:
            remember_institution(institution_id, row.get("operating_institution"), "policy_operator")
            relationships["OPERATED_BY"] += 1
        if not row.get("support_content"):
            raise ValueError(f"Missing support_content for {policy_id}")
        benefit = {"benefit_index": 1, "description": row["support_content"], "delivery_method": row.get("policy_provision_method_code")}
        policies.append({
            "id": policy_id, "idx": idx, "institution_id": institution_id, "regions": codes,
            "props": values, "benefit_id": f"{policy_id}:001", "benefit": benefit,
        })
        relationships["SUPPORTED_BY"] += len(props(row, POLICY_EVIDENCE)) + len(props(benefit, ("description", "delivery_method")))

    if selected is not None and product_ids | policy_ids != selected:
        raise ValueError("The processed inputs are missing one or more existing sample IDs")

    institutions = [
        {"institution_id": identifier, "institution_type": kind,
         "institution_name": next(iter(institution_names[identifier])) if len(institution_names[identifier]) == 1 else None}
        for identifier, kind in institution_types.items()
    ]
    nodes = {
        "FinancialProduct": len(products), "ProductDisclosure": len(products), "RateOption": len(rates_seen),
        "ProductType": len(kinds_loaded), "Institution": len(institutions), "YouthPolicy": len(policies),
        "Benefit": len(policies), "Region": len(region_codes), "Evidence": relationships["SUPPORTED_BY"],
    }
    relationships.update({
        "HAS_DISCLOSURE": len(products), "HAS_PRODUCT_TYPE": len(products), "OFFERED_BY": len(products),
        "HAS_RATE_OPTION": len(rates_seen), "HAS_BENEFIT": len(policies),
    })
    conflicts = sorted(identifier for identifier, names in institution_names.items() if len(names) > 1)
    return ImportData(institutions, products, policies, nodes, dict(relationships), conflicts)


def load_queries():
    template = TEMPLATE.read_text(encoding="utf-8")
    # Keep the verified Cypher bodies. Only substitute the three literal input tables.
    bodies = re.findall(r"^CALL \(\) \{\n  UNWIND \[\n.*?^  \] AS row\n(.*?)^\}\n", template, re.M | re.S)
    if len(bodies) != 3:
        raise ValueError("Unexpected sample Cypher layout")
    return ["UNWIND $rows AS row\n" + body for body in bodies]


class QueryAPI:
    def __init__(self, file, *, read_only=False):
        settings = dict(os.environ)
        if file is not None:
            for line in file.read_text(encoding="utf-8-sig").splitlines():
                key, sep, value = line.partition("=")
                if sep and key.strip() in {"NEO4J_URI", "NEO4J_USERNAME", "NEO4J_PASSWORD", "NEO4J_DATABASE"}:
                    settings[key.strip()] = value.strip().strip('"\'')
        uri = urlsplit(settings["NEO4J_URI"])
        db = settings.get("NEO4J_DATABASE") or "neo4j"
        if not uri.hostname or uri.username or uri.password or uri.path not in {"", "/"} or uri.query or uri.fragment:
            raise ValueError("Unexpected Neo4j URI format")
        self.headers = {"Content-Type": "application/json", "Accept": "application/json"}
        if uri.scheme == "neo4j+s" and uri.hostname.endswith(".databases.neo4j.io") and uri.port is None:
            secret = f'{settings["NEO4J_USERNAME"]}:{settings["NEO4J_PASSWORD"]}'
            self.headers["Authorization"] = "Basic " + base64.b64encode(secret.encode()).decode("ascii")
            self.endpoint = f"https://{uri.hostname}/db/{quote(db, safe='')}/query/v2"
        elif uri.scheme == "http" and uri.hostname in {"localhost", "127.0.0.1"} and uri.port:
            self.endpoint = f"http://{uri.hostname}:{uri.port}/db/{quote(db, safe='')}/query/v2"
        else:
            raise ValueError("Use a Neo4j Aura URI or a loopback HTTP endpoint for local verification")
        self.target = f"{uri.hostname}/{db}"
        self.read_only = read_only
        self.bookmarks = []

    def query(self, statement, parameters=None):
        payload = {"statement": statement, "parameters": parameters or {}, "includeCounters": True}
        if self.read_only:
            payload["accessMode"] = "Read"
        if self.bookmarks:
            payload["bookmarks"] = self.bookmarks
        body = json.dumps(payload, ensure_ascii=False, allow_nan=False)
        result = self.send(body)
        if result.get("errors"):
            error = result["errors"][0]
            raise RuntimeError(f'{error.get("code")}: {error.get("message")}')
        counters = result.get("counters", {})
        if self.read_only and (
            result.get("queryType") not in (None, "r")
            or counters.get("containsUpdates") or counters.get("containsSystemUpdates")
        ):
            raise RuntimeError("A read-only request reported database changes")
        self.bookmarks = result.get("bookmarks", self.bookmarks)
        return result.get("data", {}).get("values", []), counters

    def send(self, body):
        if os.name == "nt" and self.endpoint.startswith("https:"):
            # Use Windows' native trust store through Schannel. Keep credentials off the command line.
            escape = lambda value: json.dumps(value, ensure_ascii=False)
            config = [
                f"url = {escape(self.endpoint)}",
                *(f"header = {escape(key + ': ' + value)}" for key, value in self.headers.items()),
                f"data-binary = {escape(body)}",
            ]
            result = subprocess.run(
                ["curl.exe", "--silent", "--show-error", "--fail-with-body", "--max-time", "90", "--config", "-"],
                input="\n".join(config).encode("utf-8"),
                capture_output=True,
                timeout=95,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
            if result.returncode:
                raise RuntimeError(result.stderr.decode("utf-8", errors="replace").strip() or f"curl error {result.returncode}")
            return json.loads(result.stdout)
        request = Request(self.endpoint, data=body.encode("utf-8"), headers=self.headers)
        try:
            with urlopen(request, timeout=90) as response:
                return json.load(response)
        except HTTPError as exc:
            raise RuntimeError(f"Neo4j Query API returned HTTP {exc.code}") from None
        except URLError as exc:
            raise RuntimeError(f"Cannot connect to {self.target}: {exc.reason}") from None


def graph_counts(api):
    values, _ = api.query("""
        CALL () { MATCH (n) UNWIND labels(n) AS k WITH k, count(*) AS c RETURN collect([k, c]) AS nodes }
        CALL () { MATCH ()-[r]->() WITH type(r) AS k, count(*) AS c RETURN collect([k, c]) AS relationships }
        RETURN nodes, relationships
    """)
    return dict(values[0][0]), dict(values[0][1])


def run(api, data, batch_size):
    schema, _ = api.query("SHOW CONSTRAINTS YIELD type, labelsOrTypes, properties RETURN type, labelsOrTypes, properties")
    unique = {
        (labels[0], props_[0]) for kind, labels, props_ in schema
        if kind in {"UNIQUENESS", "NODE_PROPERTY_UNIQUENESS"} and len(labels) == len(props_) == 1
    }
    missing = set(KEYS.items()) - unique
    if missing:
        raise RuntimeError(f"Missing required uniqueness constraints: {sorted(missing)}")

    totals = Counter()
    groups = (data.institutions, data.products, data.policies)
    for kind, rows, query in zip(("institutions", "products", "policies"), groups, load_queries(), strict=True):
        for offset in range(0, len(rows), batch_size):
            batch = rows[offset:offset + batch_size]
            values, counters = api.query(query, {"rows": batch})
            if values[0][0] != len(batch):
                raise RuntimeError(f"Incomplete {kind} batch starting at row {offset}")
            totals.update({key: counters.get(key, 0) for key in ("nodesCreated", "relationshipsCreated")})
            if offset + len(batch) == len(rows) or (offset // batch_size + 1) % 10 == 0:
                print(f"{kind}: {offset + len(batch)}/{len(rows)}", flush=True)
    return totals


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, required=True)
    parser.add_argument("--credentials", type=Path)
    parser.add_argument("--sample", action="store_true", help="Use the existing sample IDs")
    parser.add_argument("--batch-size", type=int, default=60)
    parser.add_argument("--mode", choices=("dry-run", "probe", "load", "verify"), default="dry-run")
    args = parser.parse_args()
    if args.batch_size < 1:
        parser.error("--batch-size must be positive")
    data = prepare(args.data_dir, args.sample)
    print(json.dumps({
        "expected_nodes": data.nodes, "expected_relationships": data.relationships,
        "operator_name_conflicts": len(data.name_conflicts),
    }, ensure_ascii=False), flush=True)
    if args.mode == "dry-run":
        return
    api = QueryAPI(args.credentials, read_only=args.mode != "load")
    print(f"target: {api.target}", flush=True)
    if args.mode == "load":
        print("write counters:", json.dumps(run(api, data, args.batch_size)), flush=True)
    nodes, relationships = graph_counts(api)
    print(json.dumps({
        "nodes": nodes, "relationships": relationships,
        "total_nodes": sum(nodes.values()), "total_relationships": sum(relationships.values()),
    }), flush=True)
    if args.mode != "probe" and (nodes != data.nodes or relationships != data.relationships):
        raise RuntimeError("Graph counts differ from the processed data for this scope")


if __name__ == "__main__":
    try:
        main()
    except (KeyError, OSError, ValueError, RuntimeError) as exc:
        sys.exit(str(exc))
```

</details>

<a id="source-schema" name="source-schema"></a>

#### `neo4j_sample_30_schema.cypher`

저장소 경로는 `scripts/neo4j_sample_30_schema.cypher`입니다.

<details>
<summary>전체 코드 펼치기</summary>

```cypher
CREATE CONSTRAINT sample_product_id_unique IF NOT EXISTS
FOR (n:FinancialProduct) REQUIRE n.product_id IS UNIQUE;

CREATE CONSTRAINT sample_disclosure_id_unique IF NOT EXISTS
FOR (n:ProductDisclosure) REQUIRE n.disclosure_id IS UNIQUE;

CREATE CONSTRAINT sample_rate_option_id_unique IF NOT EXISTS
FOR (n:RateOption) REQUIRE n.rate_option_id IS UNIQUE;

CREATE CONSTRAINT sample_product_type_code_unique IF NOT EXISTS
FOR (n:ProductType) REQUIRE n.product_type_code IS UNIQUE;

CREATE CONSTRAINT sample_institution_id_unique IF NOT EXISTS
FOR (n:Institution) REQUIRE n.institution_id IS UNIQUE;

CREATE CONSTRAINT sample_policy_id_unique IF NOT EXISTS
FOR (n:YouthPolicy) REQUIRE n.policy_id IS UNIQUE;

CREATE CONSTRAINT sample_benefit_id_unique IF NOT EXISTS
FOR (n:Benefit) REQUIRE n.benefit_id IS UNIQUE;

CREATE CONSTRAINT sample_region_code_unique IF NOT EXISTS
FOR (n:Region) REQUIRE n.region_code IS UNIQUE;

CREATE CONSTRAINT sample_evidence_id_unique IF NOT EXISTS
FOR (n:Evidence) REQUIRE n.evidence_id IS UNIQUE;

CREATE RANGE INDEX financial_product_name_range IF NOT EXISTS
FOR (n:FinancialProduct) ON (n.product_name);
```

</details>

<a id="source-load" name="source-load"></a>

#### `neo4j_sample_30_load.cypher`

저장소 경로는 `scripts/neo4j_sample_30_load.cypher`입니다.

<details>
<summary>전체 코드 펼치기</summary>

```cypher
// Run the entire statement on the newly created sample database after applying the constraints.
// Input: mle-01-final-team1/data/processed. Evidence points to the processed JSON actually used.
CALL () {
  UNWIND [
    {institution_id: "0010001", institution_type: "financial", institution_name: "우리은행"},
    {institution_id: "0010016", institution_type: "financial", institution_name: "아이엠뱅크"},
    {institution_id: "0010019", institution_type: "financial", institution_name: "광주은행"},
    {institution_id: "0010024", institution_type: "financial", institution_name: "경남은행"},
    {institution_id: "0010345", institution_type: "financial", institution_name: "애큐온저축은행"},
    {institution_id: "0010346", institution_type: "financial", institution_name: "OSB저축은행"},
    {institution_id: "0010349", institution_type: "financial", institution_name: "디비저축은행"},
    {institution_id: "0010388", institution_type: "financial", institution_name: "다올저축은행"},
    {institution_id: "0010002", institution_type: "financial", institution_name: "한국스탠다드차타드은행"},
    {institution_id: "0010017", institution_type: "financial", institution_name: "부산은행"},
    {institution_id: "0010594", institution_type: "financial", institution_name: "에이비엘생명보험주식회사"},
    {institution_id: "6130000", institution_type: "policy_operator", institution_name: "전남광주통합특별시"},
    {institution_id: "4530246", institution_type: "policy_operator", institution_name: "건강증진과"},
    {institution_id: "4520385", institution_type: "policy_operator", institution_name: "일자리경제과"},
    {institution_id: "6114555", institution_type: "policy_operator", institution_name: "서울특별시 경제실 경제일자리기획관 일자리정책과"},
    {institution_id: "4620136", institution_type: "policy_operator", institution_name: null}
  ] AS row
  MERGE (i:Institution {institution_id: row.institution_id})
  SET i += row
  RETURN count(*) AS institutions
}
CALL () {
  UNWIND [
    {id: "fss:deposit:0010001:WR0001B", idx: 0, dataset: "deposit", institution_id: "0010001", disclosure_id: "fss:deposit:0010001:WR0001B:202610", product_type_name: "정기예금", props: {product_name: "WON플러스예금", product_code: "WR0001B", join_method: ["인터넷", "스마트폰", "전화(텔레뱅킹)"], special_condition: "해당사항 없음", min_subscription_amount_krw: 10000, additional_note: "- 가입기간: 1~36개월\n- 최소가입금액: 1만원 이상\n- 만기일을 일,월 단위로 자유롭게 선택 가능\n- 만기해지 시 신규일 당시 영업점과 인터넷 홈페이지에 고시된 계약기간별 금리 적용", eligible_member: "실명의 개인", join_restriction_code: "1"}, join_method_json: "[\"인터넷\",\"스마트폰\",\"전화(텔레뱅킹)\"]", disclosure: {product_id: "fss:deposit:0010001:WR0001B", disclosure_month: "202610", disclosure_start_date: "2026-10-20", disclosure_end_date_status: "not_provided"}, rates: [{rate_id: "fss:deposit:0010001:WR0001B:202610:S:1", idx: 0, props: {rate_type_code: "S", rate_type: "단리", term_months: 1, base_rate: 2.7, max_rate: 2.7, base_rate_basis: "advertised_base_rate", max_rate_basis: "advertised_max_rate"}}, {rate_id: "fss:deposit:0010001:WR0001B:202610:S:3", idx: 1, props: {rate_type_code: "S", rate_type: "단리", term_months: 3, base_rate: 3.1, max_rate: 3.1, base_rate_basis: "advertised_base_rate", max_rate_basis: "advertised_max_rate"}}, {rate_id: "fss:deposit:0010001:WR0001B:202610:S:6", idx: 2, props: {rate_type_code: "S", rate_type: "단리", term_months: 6, base_rate: 3.4, max_rate: 3.4, base_rate_basis: "advertised_base_rate", max_rate_basis: "advertised_max_rate"}}, {rate_id: "fss:deposit:0010001:WR0001B:202610:S:12", idx: 3, props: {rate_type_code: "S", rate_type: "단리", term_months: 12, base_rate: 3.6, max_rate: 3.6, base_rate_basis: "advertised_base_rate", max_rate_basis: "advertised_max_rate"}}, {rate_id: "fss:deposit:0010001:WR0001B:202610:S:24", idx: 4, props: {rate_type_code: "S", rate_type: "단리", term_months: 24, base_rate: 3, max_rate: 3, base_rate_basis: "advertised_base_rate", max_rate_basis: "advertised_max_rate"}}, {rate_id: "fss:deposit:0010001:WR0001B:202610:S:36", idx: 5, props: {rate_type_code: "S", rate_type: "단리", term_months: 36, base_rate: 2.7, max_rate: 2.7, base_rate_basis: "advertised_base_rate", max_rate_basis: "advertised_max_rate"}}]},
    {id: "fss:deposit:0010016:10511008001166004", idx: 2, dataset: "deposit", institution_id: "0010016", disclosure_id: "fss:deposit:0010016:10511008001166004:202610", product_type_name: "정기예금", props: {product_name: "iM함께예금", product_code: "10511008001166004", join_method: ["영업점", "인터넷", "스마트폰"], special_condition: "* 최고우대금리: 연0.45%p\n- 전월 총수신 평잔 30만원 이상 또는 상품 가입 전 첫만남플러스통장 보유\n- 상품 가입 전 당행 주택청약상품 보유\n- 신규일 \"iM함께적금\" 동시 가입 및 만기(12회 불입) 보유 \n- 당행 오픈뱅킹서비스에 다른 은행 계좌 등록\n각 연0.10%p                       \n* 해당 상품을 인터넷/모바일뱅킹을 통해 가입: 연0.05%p", additional_note: "계좌당 가입 최저한도 : 100만원", eligible_member: "실명의 개인 및 개인사업자", join_restriction_code: "1"}, join_method_json: "[\"영업점\",\"인터넷\",\"스마트폰\"]", disclosure: {product_id: "fss:deposit:0010016:10511008001166004", disclosure_month: "202610", disclosure_start_date: "2026-10-20", disclosure_end_date_status: "not_provided"}, rates: [{rate_id: "fss:deposit:0010016:10511008001166004:202610:S:12", idx: 10, props: {rate_type_code: "S", rate_type: "단리", term_months: 12, base_rate: 3.1, max_rate: 3.55, base_rate_basis: "advertised_base_rate", max_rate_basis: "advertised_max_rate"}}]},
    {id: "fss:deposit:0010019:TD11300031000", idx: 8, dataset: "deposit", institution_id: "0010019", disclosure_id: "fss:deposit:0010019:TD11300031000:202610", product_type_name: "정기예금", props: {product_name: "스마트모아Dream정기예금", product_code: "TD11300031000", join_method: ["인터넷", "스마트폰"], special_condition: "▶ 1년미만, 1천만원이상 0.10%p\n▶ 1년이상, 1천만원이상 0.20%p", min_subscription_amount_krw: 1000000, additional_note: "1. 가입기간 : 1개월이상 3년제\n2. 최소가입금액 : 100만원이상", eligible_member: "개인 및 개인사업자", join_restriction_code: "1"}, join_method_json: "[\"인터넷\",\"스마트폰\"]", disclosure: {product_id: "fss:deposit:0010019:TD11300031000", disclosure_month: "202610", disclosure_start_date: "2026-10-20", disclosure_end_date_status: "not_provided"}, rates: [{rate_id: "fss:deposit:0010019:TD11300031000:202610:S:1", idx: 34, props: {rate_type_code: "S", rate_type: "단리", term_months: 1, base_rate: 2.37, max_rate: 2.47, base_rate_basis: "advertised_base_rate", max_rate_basis: "advertised_max_rate"}}, {rate_id: "fss:deposit:0010019:TD11300031000:202610:S:3", idx: 35, props: {rate_type_code: "S", rate_type: "단리", term_months: 3, base_rate: 2.77, max_rate: 2.87, base_rate_basis: "advertised_base_rate", max_rate_basis: "advertised_max_rate"}}, {rate_id: "fss:deposit:0010019:TD11300031000:202610:S:6", idx: 36, props: {rate_type_code: "S", rate_type: "단리", term_months: 6, base_rate: 3.11, max_rate: 3.21, base_rate_basis: "advertised_base_rate", max_rate_basis: "advertised_max_rate"}}, {rate_id: "fss:deposit:0010019:TD11300031000:202610:S:12", idx: 37, props: {rate_type_code: "S", rate_type: "단리", term_months: 12, base_rate: 3.17, max_rate: 3.37, base_rate_basis: "advertised_base_rate", max_rate_basis: "advertised_max_rate"}}, {rate_id: "fss:deposit:0010019:TD11300031000:202610:S:24", idx: 38, props: {rate_type_code: "S", rate_type: "단리", term_months: 24, base_rate: 2.94, max_rate: 3.14, base_rate_basis: "advertised_base_rate", max_rate_basis: "advertised_max_rate"}}, {rate_id: "fss:deposit:0010019:TD11300031000:202610:S:36", idx: 39, props: {rate_type_code: "S", rate_type: "단리", term_months: 36, base_rate: 2.75, max_rate: 2.95, base_rate_basis: "advertised_base_rate", max_rate_basis: "advertised_max_rate"}}]},
    {id: "fss:deposit:0010024:21001280", idx: 18, dataset: "deposit", institution_id: "0010024", disclosure_id: "fss:deposit:0010024:21001280:202610", product_type_name: "정기예금", props: {product_name: "The든든예금(시즌2)", product_code: "21001280", join_method: ["스마트폰"], special_condition: "①마케팅동의 및 모바일메시지 수신동의 0.05%\n②신규고객 우대(최근 12개월 신규이력·해지이력 미보유) 0.40%\n③이벤트금리(비대면금리) 최대 1.10% (3개월 0.70% / 6, 9개월 0.80% / 12개월 1.10%)", additional_note: "1. 이 예금의 계약기간은 3개월, 6개월, 9개월, 12개월로 한다.\n2. 가입좌수 제한없으며, 가입금액은 1인당 최소 100만원 이상 10억원 이하이다.", eligible_member: "개인", join_restriction_code: "1"}, join_method_json: "[\"스마트폰\"]", disclosure: {product_id: "fss:deposit:0010024:21001280", disclosure_month: "202610", disclosure_start_date: "2026-10-20", disclosure_end_date: "2026-12-31", disclosure_end_date_status: "present"}, rates: [{rate_id: "fss:deposit:0010024:21001280:202610:S:3", idx: 73, props: {rate_type_code: "S", rate_type: "단리", term_months: 3, base_rate: 2.5, max_rate: 3.65, base_rate_basis: "advertised_base_rate", max_rate_basis: "advertised_max_rate"}}, {rate_id: "fss:deposit:0010024:21001280:202610:S:6", idx: 74, props: {rate_type_code: "S", rate_type: "단리", term_months: 6, base_rate: 2.5, max_rate: 3.75, base_rate_basis: "advertised_base_rate", max_rate_basis: "advertised_max_rate"}}, {rate_id: "fss:deposit:0010024:21001280:202610:S:12", idx: 75, props: {rate_type_code: "S", rate_type: "단리", term_months: 12, base_rate: 2.55, max_rate: 4.1, base_rate_basis: "advertised_base_rate", max_rate_basis: "advertised_max_rate"}}]},
    {id: "fss:deposit:0010345:HK00001", idx: 40, dataset: "deposit", institution_id: "0010345", disclosure_id: "fss:deposit:0010345:HK00001:202610", product_type_name: "정기예금", props: {product_name: "정기예금", product_code: "HK00001", join_method: ["영업점", "인터넷", "스마트폰", "전화(텔레뱅킹)"], special_condition: "없음", additional_note: "가입금액 1백만원이상", eligible_member: "개인,개인사업자,법인", join_restriction_code: "1"}, join_method_json: "[\"영업점\",\"인터넷\",\"스마트폰\",\"전화(텔레뱅킹)\"]", disclosure: {product_id: "fss:deposit:0010345:HK00001", disclosure_month: "202610", disclosure_start_date: "2026-11-09", disclosure_end_date_status: "not_provided"}, rates: [{rate_id: "fss:deposit:0010345:HK00001:202610:S:1", idx: 164, props: {rate_type_code: "S", rate_type: "단리", term_months: 1, base_rate: 1, max_rate: 1, base_rate_basis: "advertised_base_rate", max_rate_basis: "advertised_max_rate"}}, {rate_id: "fss:deposit:0010345:HK00001:202610:S:3", idx: 165, props: {rate_type_code: "S", rate_type: "단리", term_months: 3, base_rate: 1.3, max_rate: 1.3, base_rate_basis: "advertised_base_rate", max_rate_basis: "advertised_max_rate"}}, {rate_id: "fss:deposit:0010345:HK00001:202610:S:6", idx: 166, props: {rate_type_code: "S", rate_type: "단리", term_months: 6, base_rate: 4, max_rate: 4, base_rate_basis: "advertised_base_rate", max_rate_basis: "advertised_max_rate"}}, {rate_id: "fss:deposit:0010345:HK00001:202610:S:12", idx: 167, props: {rate_type_code: "S", rate_type: "단리", term_months: 12, base_rate: 4.03, max_rate: 4.03, base_rate_basis: "advertised_base_rate", max_rate_basis: "advertised_max_rate"}}, {rate_id: "fss:deposit:0010345:HK00001:202610:S:24", idx: 168, props: {rate_type_code: "S", rate_type: "단리", term_months: 24, base_rate: 4, max_rate: 4, base_rate_basis: "advertised_base_rate", max_rate_basis: "advertised_max_rate"}}, {rate_id: "fss:deposit:0010345:HK00001:202610:S:36", idx: 169, props: {rate_type_code: "S", rate_type: "단리", term_months: 36, base_rate: 3.9, max_rate: 3.9, base_rate_basis: "advertised_base_rate", max_rate_basis: "advertised_max_rate"}}, {rate_id: "fss:deposit:0010345:HK00001:202610:M:1", idx: 170, props: {rate_type_code: "M", rate_type: "복리", term_months: 1, base_rate: 1, max_rate: 1, base_rate_basis: "advertised_base_rate", max_rate_basis: "advertised_max_rate"}}, {rate_id: "fss:deposit:0010345:HK00001:202610:M:3", idx: 171, props: {rate_type_code: "M", rate_type: "복리", term_months: 3, base_rate: 1.3, max_rate: 1.3, base_rate_basis: "advertised_base_rate", max_rate_basis: "advertised_max_rate"}}, {rate_id: "fss:deposit:0010345:HK00001:202610:M:6", idx: 172, props: {rate_type_code: "M", rate_type: "복리", term_months: 6, base_rate: 4, max_rate: 4, base_rate_basis: "advertised_base_rate", max_rate_basis: "advertised_max_rate"}}, {rate_id: "fss:deposit:0010345:HK00001:202610:M:12", idx: 173, props: {rate_type_code: "M", rate_type: "복리", term_months: 12, base_rate: 4.03, max_rate: 4.03, base_rate_basis: "advertised_base_rate", max_rate_basis: "advertised_max_rate"}}, {rate_id: "fss:deposit:0010345:HK00001:202610:M:24", idx: 174, props: {rate_type_code: "M", rate_type: "복리", term_months: 24, base_rate: 4, max_rate: 4, base_rate_basis: "advertised_base_rate", max_rate_basis: "advertised_max_rate"}}, {rate_id: "fss:deposit:0010345:HK00001:202610:M:36", idx: 175, props: {rate_type_code: "M", rate_type: "복리", term_months: 36, base_rate: 3.9, max_rate: 3.9, base_rate_basis: "advertised_base_rate", max_rate_basis: "advertised_max_rate"}}]},
    {id: "fss:deposit:0010346:24000", idx: 49, dataset: "deposit", institution_id: "0010346", disclosure_id: "fss:deposit:0010346:24000:202610", product_type_name: "정기예금", props: {product_name: "정기예금", product_code: "24000", join_method: ["영업점"], special_condition: "없음", additional_note: "-가입금액 : 10만원 이상\n-시장금리에 변동없는 최초 약정금리로 이자 수령", eligible_member: "제한없음", join_restriction_code: "1"}, join_method_json: "[\"영업점\"]", disclosure: {product_id: "fss:deposit:0010346:24000", disclosure_month: "202610", disclosure_start_date: "2026-11-02", disclosure_end_date_status: "not_provided"}, rates: [{rate_id: "fss:deposit:0010346:24000:202610:S:1", idx: 201, props: {rate_type_code: "S", rate_type: "단리", term_months: 1, base_rate: 1.2, max_rate: 1.2, base_rate_basis: "advertised_base_rate", max_rate_basis: "advertised_max_rate"}}, {rate_id: "fss:deposit:0010346:24000:202610:S:3", idx: 202, props: {rate_type_code: "S", rate_type: "단리", term_months: 3, base_rate: 2, max_rate: 2, base_rate_basis: "advertised_base_rate", max_rate_basis: "advertised_max_rate"}}, {rate_id: "fss:deposit:0010346:24000:202610:S:6", idx: 203, props: {rate_type_code: "S", rate_type: "단리", term_months: 6, base_rate: 3, max_rate: 3, base_rate_basis: "advertised_base_rate", max_rate_basis: "advertised_max_rate"}}, {rate_id: "fss:deposit:0010346:24000:202610:S:12", idx: 204, props: {rate_type_code: "S", rate_type: "단리", term_months: 12, base_rate: 4.1, max_rate: 4.1, base_rate_basis: "advertised_base_rate", max_rate_basis: "advertised_max_rate"}}, {rate_id: "fss:deposit:0010346:24000:202610:S:24", idx: 205, props: {rate_type_code: "S", rate_type: "단리", term_months: 24, base_rate: 2.9, max_rate: 2.9, base_rate_basis: "advertised_base_rate", max_rate_basis: "advertised_max_rate"}}, {rate_id: "fss:deposit:0010346:24000:202610:S:36", idx: 206, props: {rate_type_code: "S", rate_type: "단리", term_months: 36, base_rate: 2.9, max_rate: 2.9, base_rate_basis: "advertised_base_rate", max_rate_basis: "advertised_max_rate"}}, {rate_id: "fss:deposit:0010346:24000:202610:M:1", idx: 207, props: {rate_type_code: "M", rate_type: "복리", term_months: 1, base_rate: 1.2, max_rate: 1.2, base_rate_basis: "advertised_base_rate", max_rate_basis: "advertised_max_rate"}}, {rate_id: "fss:deposit:0010346:24000:202610:M:3", idx: 208, props: {rate_type_code: "M", rate_type: "복리", term_months: 3, base_rate: 2, max_rate: 2, base_rate_basis: "advertised_base_rate", max_rate_basis: "advertised_max_rate"}}, {rate_id: "fss:deposit:0010346:24000:202610:M:6", idx: 209, props: {rate_type_code: "M", rate_type: "복리", term_months: 6, base_rate: 3, max_rate: 3, base_rate_basis: "advertised_base_rate", max_rate_basis: "advertised_max_rate"}}, {rate_id: "fss:deposit:0010346:24000:202610:M:12", idx: 210, props: {rate_type_code: "M", rate_type: "복리", term_months: 12, base_rate: 4.1, max_rate: 4.1, base_rate_basis: "advertised_base_rate", max_rate_basis: "advertised_max_rate"}}, {rate_id: "fss:deposit:0010346:24000:202610:M:24", idx: 211, props: {rate_type_code: "M", rate_type: "복리", term_months: 24, base_rate: 2.9, max_rate: 2.9, base_rate_basis: "advertised_base_rate", max_rate_basis: "advertised_max_rate"}}, {rate_id: "fss:deposit:0010346:24000:202610:M:36", idx: 212, props: {rate_type_code: "M", rate_type: "복리", term_months: 36, base_rate: 2.9, max_rate: 2.9, base_rate_basis: "advertised_base_rate", max_rate_basis: "advertised_max_rate"}}]},
    {id: "fss:deposit:0010349:240007", idx: 54, dataset: "deposit", institution_id: "0010349", disclosure_id: "fss:deposit:0010349:240007:202610", product_type_name: "정기예금", props: {product_name: "E-정기예금", product_code: "240007", join_method: ["인터넷"], special_condition: "해당사항없음", min_subscription_amount_krw: 100000, additional_note: "최소가입금액 : 10만원이상 / 가입채널 : 인터넷뱅킹", eligible_member: "실명의 개인/법인", join_restriction_code: "1"}, join_method_json: "[\"인터넷\"]", disclosure: {product_id: "fss:deposit:0010349:240007", disclosure_month: "202610", disclosure_start_date: "2026-11-17", disclosure_end_date_status: "not_provided"}, rates: [{rate_id: "fss:deposit:0010349:240007:202610:S:1", idx: 239, props: {rate_type_code: "S", rate_type: "단리", term_months: 1, base_rate: 1.3, max_rate: 1.3, base_rate_basis: "advertised_base_rate", max_rate_basis: "advertised_max_rate"}}, {rate_id: "fss:deposit:0010349:240007:202610:S:3", idx: 240, props: {rate_type_code: "S", rate_type: "단리", term_months: 3, base_rate: 2, max_rate: 2, base_rate_basis: "advertised_base_rate", max_rate_basis: "advertised_max_rate"}}, {rate_id: "fss:deposit:0010349:240007:202610:S:6", idx: 241, props: {rate_type_code: "S", rate_type: "단리", term_months: 6, base_rate: 2.2, max_rate: 2.2, base_rate_basis: "advertised_base_rate", max_rate_basis: "advertised_max_rate"}}, {rate_id: "fss:deposit:0010349:240007:202610:S:12", idx: 242, props: {rate_type_code: "S", rate_type: "단리", term_months: 12, base_rate: 3.93, max_rate: 3.93, base_rate_basis: "advertised_base_rate", max_rate_basis: "advertised_max_rate"}}, {rate_id: "fss:deposit:0010349:240007:202610:S:24", idx: 243, props: {rate_type_code: "S", rate_type: "단리", term_months: 24, base_rate: 2.1, max_rate: 2.1, base_rate_basis: "advertised_base_rate", max_rate_basis: "advertised_max_rate"}}, {rate_id: "fss:deposit:0010349:240007:202610:S:36", idx: 244, props: {rate_type_code: "S", rate_type: "단리", term_months: 36, base_rate: 2.1, max_rate: 2.1, base_rate_basis: "advertised_base_rate", max_rate_basis: "advertised_max_rate"}}, {rate_id: "fss:deposit:0010349:240007:202610:M:1", idx: 245, props: {rate_type_code: "M", rate_type: "복리", term_months: 1, base_rate: 1.3, max_rate: 1.3, base_rate_basis: "advertised_base_rate", max_rate_basis: "advertised_max_rate"}}, {rate_id: "fss:deposit:0010349:240007:202610:M:3", idx: 246, props: {rate_type_code: "M", rate_type: "복리", term_months: 3, base_rate: 2, max_rate: 2, base_rate_basis: "advertised_base_rate", max_rate_basis: "advertised_max_rate"}}, {rate_id: "fss:deposit:0010349:240007:202610:M:6", idx: 247, props: {rate_type_code: "M", rate_type: "복리", term_months: 6, base_rate: 2.2, max_rate: 2.2, base_rate_basis: "advertised_base_rate", max_rate_basis: "advertised_max_rate"}}, {rate_id: "fss:deposit:0010349:240007:202610:M:12", idx: 248, props: {rate_type_code: "M", rate_type: "복리", term_months: 12, base_rate: 3.93, max_rate: 3.93, base_rate_basis: "advertised_base_rate", max_rate_basis: "advertised_max_rate"}}, {rate_id: "fss:deposit:0010349:240007:202610:M:24", idx: 249, props: {rate_type_code: "M", rate_type: "복리", term_months: 24, base_rate: 2.1, max_rate: 2.1, base_rate_basis: "advertised_base_rate", max_rate_basis: "advertised_max_rate"}}, {rate_id: "fss:deposit:0010349:240007:202610:M:36", idx: 250, props: {rate_type_code: "M", rate_type: "복리", term_months: 36, base_rate: 2.1, max_rate: 2.1, base_rate_basis: "advertised_base_rate", max_rate_basis: "advertised_max_rate"}}]},
    {id: "fss:saving:0010001:WR0001F", idx: 0, dataset: "savings", institution_id: "0010001", disclosure_id: "fss:saving:0010001:WR0001F:202610", product_type_name: "적금", props: {product_name: "우리SUPER주거래적금", product_code: "WR0001F", join_method: ["영업점", "인터넷", "스마트폰", "전화(텔레뱅킹)"], special_condition: "1.우리은행 입출식 계좌에서 각 항목별 실적 월 수가 계약기간의 1/2이상인 경우\n가.급여/연금 이체:연 0.7%p\n나.공과금 자동이체 출금: 0.3%p\n다.우리카드사 신용/체크카드 결제 10만원 이상: 연 0.3%p\n2.상품서비스 마케팅 동의 항목 중 전화(휴대폰) 및 SMS항목을 모두 동의 후 만기까지 유지 : 연 0.1%p\n3.금리쿠폰을 적용", additional_note: "1. 가입기간 : 1년/2년/3년\n2. 가입금액 : 월 50만원 이내", eligible_member: "실명의 개인", join_restriction_code: "1"}, join_method_json: "[\"영업점\",\"인터넷\",\"스마트폰\",\"전화(텔레뱅킹)\"]", disclosure: {product_id: "fss:saving:0010001:WR0001F", disclosure_month: "202610", disclosure_start_date: "2026-10-20", disclosure_end_date_status: "not_provided"}, rates: [{rate_id: "fss:saving:0010001:WR0001F:202610:S:12:S", idx: 0, props: {rate_type_code: "S", rate_type: "단리", saving_type_code: "S", saving_type: "정액적립식", term_months: 12, base_rate: 2.45, max_rate: 3.85, base_rate_basis: "advertised_base_rate", max_rate_basis: "advertised_max_rate"}}, {rate_id: "fss:saving:0010001:WR0001F:202610:S:24:S", idx: 1, props: {rate_type_code: "S", rate_type: "단리", saving_type_code: "S", saving_type: "정액적립식", term_months: 24, base_rate: 2.4, max_rate: 3.8, base_rate_basis: "advertised_base_rate", max_rate_basis: "advertised_max_rate"}}, {rate_id: "fss:saving:0010001:WR0001F:202610:S:36:S", idx: 2, props: {rate_type_code: "S", rate_type: "단리", saving_type_code: "S", saving_type: "정액적립식", term_months: 36, base_rate: 2.4, max_rate: 3.8, base_rate_basis: "advertised_base_rate", max_rate_basis: "advertised_max_rate"}}, {rate_id: "fss:saving:0010001:WR0001F:202610:S:12:F", idx: 3, props: {rate_type_code: "S", rate_type: "단리", saving_type_code: "F", saving_type: "자유적립식", term_months: 12, base_rate: 2.45, max_rate: 3.85, base_rate_basis: "advertised_base_rate", max_rate_basis: "advertised_max_rate"}}, {rate_id: "fss:saving:0010001:WR0001F:202610:S:24:F", idx: 4, props: {rate_type_code: "S", rate_type: "단리", saving_type_code: "F", saving_type: "자유적립식", term_months: 24, base_rate: 2.4, max_rate: 3.8, base_rate_basis: "advertised_base_rate", max_rate_basis: "advertised_max_rate"}}, {rate_id: "fss:saving:0010001:WR0001F:202610:S:36:F", idx: 5, props: {rate_type_code: "S", rate_type: "단리", saving_type_code: "F", saving_type: "자유적립식", term_months: 36, base_rate: 2.4, max_rate: 3.8, base_rate_basis: "advertised_base_rate", max_rate_basis: "advertised_max_rate"}}]},
    {id: "fss:saving:0010001:WR0001L", idx: 1, dataset: "savings", institution_id: "0010001", disclosure_id: "fss:saving:0010001:WR0001L:202610", product_type_name: "적금", props: {product_name: "WON적금", product_code: "WR0001L", join_method: ["스마트폰", "전화(텔레뱅킹)"], special_condition: "1. 아래 각 항(가, 나)의 조건을 충족하는 경우 합산 최대 연 0.2%p 우대\n가. 이 적금을 우리꿈통장, WON통장에 연결하여 가입하는 경우 : 0.1%p\n나. 우리 오픈뱅킹 서비스에 타행계좌가 등록되어 있는 경우 : 연 0.1%p", additional_note: "1. 가입기간 : 1년\n2. 가입금액 : 월 50만원 이내", eligible_member: "실명의 개인", join_restriction_code: "1"}, join_method_json: "[\"스마트폰\",\"전화(텔레뱅킹)\"]", disclosure: {product_id: "fss:saving:0010001:WR0001L", disclosure_month: "202610", disclosure_start_date: "2026-10-20", disclosure_end_date_status: "not_provided"}, rates: [{rate_id: "fss:saving:0010001:WR0001L:202610:S:12:S", idx: 6, props: {rate_type_code: "S", rate_type: "단리", saving_type_code: "S", saving_type: "정액적립식", term_months: 12, base_rate: 3.2, max_rate: 3.4, base_rate_basis: "advertised_base_rate", max_rate_basis: "advertised_max_rate"}}, {rate_id: "fss:saving:0010001:WR0001L:202610:S:12:F", idx: 7, props: {rate_type_code: "S", rate_type: "단리", saving_type_code: "F", saving_type: "자유적립식", term_months: 12, base_rate: 3.2, max_rate: 3.4, base_rate_basis: "advertised_base_rate", max_rate_basis: "advertised_max_rate"}}]},
    {id: "fss:saving:0010349:0803", idx: 66, dataset: "savings", institution_id: "0010349", disclosure_id: "fss:saving:0010349:0803:202610", product_type_name: "적금", props: {product_name: "M-Dream Big 자유적금 (모바일)", product_code: "0803", join_method: ["스마트폰"], special_condition: "* 우대이율: 만기 유지시 만기축하 이율 연 0.40% 적용 - 기본이율 3.60% + 우대이율 0.40% ※ 우대이율은 중도해지시에는 적용되지 않습니다. - 자세한 내용은 당사 모바일뱅킹 APP을 통해 확인하여 주시기 바랍니다.", min_subscription_amount_krw: 1000, additional_note: "- 최소가입금액: 1,000원 이상 \n- 한도: 분기당 50만원(연 2백만원) * 분기 예) 1~3월, 4~6월, 7~9월, 10~12월", eligible_member: "만 19세 이상 실명의 개인고객 (1인 1계좌 한정)", join_restriction_code: "1"}, join_method_json: "[\"스마트폰\"]", disclosure: {product_id: "fss:saving:0010349:0803", disclosure_month: "202610", disclosure_start_date: "2026-09-21", disclosure_end_date_status: "not_provided"}, rates: [{rate_id: "fss:saving:0010349:0803:202610:M:12:F", idx: 197, props: {rate_type_code: "M", rate_type: "복리", saving_type_code: "F", saving_type: "자유적립식", term_months: 12, base_rate: 3.6, max_rate: 4, base_rate_basis: "advertised_base_rate", max_rate_basis: "advertised_max_rate"}}]},
    {id: "fss:saving:0010349:310000", idx: 67, dataset: "savings", institution_id: "0010349", disclosure_id: "fss:saving:0010349:310000:202610", product_type_name: "적금", props: {product_name: "정기적금", product_code: "310000", join_method: ["영업점"], special_condition: "해당사항 없음", min_subscription_amount_krw: 10000, additional_note: "최소가입금액 : 1만원 이상", eligible_member: "개인 / 개인사업자 / 법인", join_restriction_code: "1"}, join_method_json: "[\"영업점\"]", disclosure: {product_id: "fss:saving:0010349:310000", disclosure_month: "202610", disclosure_start_date: "2026-09-21", disclosure_end_date_status: "not_provided"}, rates: [{rate_id: "fss:saving:0010349:310000:202610:M:36:S", idx: 198, props: {rate_type_code: "M", rate_type: "복리", saving_type_code: "S", saving_type: "정액적립식", term_months: 36, base_rate: 3.1, max_rate: 3.1, base_rate_basis: "advertised_base_rate", max_rate_basis: "advertised_max_rate"}}, {rate_id: "fss:saving:0010349:310000:202610:M:24:S", idx: 199, props: {rate_type_code: "M", rate_type: "복리", saving_type_code: "S", saving_type: "정액적립식", term_months: 24, base_rate: 3.1, max_rate: 3.1, base_rate_basis: "advertised_base_rate", max_rate_basis: "advertised_max_rate"}}, {rate_id: "fss:saving:0010349:310000:202610:M:12:S", idx: 200, props: {rate_type_code: "M", rate_type: "복리", saving_type_code: "S", saving_type: "정액적립식", term_months: 12, base_rate: 3.5, max_rate: 3.5, base_rate_basis: "advertised_base_rate", max_rate_basis: "advertised_max_rate"}}, {rate_id: "fss:saving:0010349:310000:202610:M:6:S", idx: 201, props: {rate_type_code: "M", rate_type: "복리", saving_type_code: "S", saving_type: "정액적립식", term_months: 6, base_rate: 2.3, max_rate: 2.3, base_rate_basis: "advertised_base_rate", max_rate_basis: "advertised_max_rate"}}, {rate_id: "fss:saving:0010349:310000:202610:S:36:S", idx: 202, props: {rate_type_code: "S", rate_type: "단리", saving_type_code: "S", saving_type: "정액적립식", term_months: 36, base_rate: 3.1, max_rate: 3.1, base_rate_basis: "advertised_base_rate", max_rate_basis: "advertised_max_rate"}}, {rate_id: "fss:saving:0010349:310000:202610:S:24:S", idx: 203, props: {rate_type_code: "S", rate_type: "단리", saving_type_code: "S", saving_type: "정액적립식", term_months: 24, base_rate: 3.1, max_rate: 3.1, base_rate_basis: "advertised_base_rate", max_rate_basis: "advertised_max_rate"}}, {rate_id: "fss:saving:0010349:310000:202610:S:12:S", idx: 204, props: {rate_type_code: "S", rate_type: "단리", saving_type_code: "S", saving_type: "정액적립식", term_months: 12, base_rate: 3.5, max_rate: 3.5, base_rate_basis: "advertised_base_rate", max_rate_basis: "advertised_max_rate"}}, {rate_id: "fss:saving:0010349:310000:202610:S:6:S", idx: 205, props: {rate_type_code: "S", rate_type: "단리", saving_type_code: "S", saving_type: "정액적립식", term_months: 6, base_rate: 2.3, max_rate: 2.3, base_rate_basis: "advertised_base_rate", max_rate_basis: "advertised_max_rate"}}]},
    {id: "fss:saving:0010388:310024", idx: 105, dataset: "savings", institution_id: "0010388", disclosure_id: "fss:saving:0010388:310024:202610", product_type_name: "적금", props: {product_name: "Fi 시드머니 적금", product_code: "310024", special_condition: "없음", additional_note: "- 해당상품은 가입플랜별 가입기간 및 가입금액이 상이\n- 판매채널 : 영업점, 모바일뱅킹(다올디지털뱅크 Fi(파이))", eligible_member: "제한없음", join_restriction_code: "1"}, join_method_json: "null", disclosure: {product_id: "fss:saving:0010388:310024", disclosure_month: "202610", disclosure_start_date: "2026-09-21", disclosure_end_date_status: "not_provided"}, rates: [{rate_id: "fss:saving:0010388:310024:202610:S:6:S", idx: 361, props: {rate_type_code: "S", rate_type: "단리", saving_type_code: "S", saving_type: "정액적립식", term_months: 6, base_rate: 4, max_rate: 4, base_rate_basis: "advertised_base_rate", max_rate_basis: "advertised_max_rate"}}, {rate_id: "fss:saving:0010388:310024:202610:S:12:S", idx: 362, props: {rate_type_code: "S", rate_type: "단리", saving_type_code: "S", saving_type: "정액적립식", term_months: 12, base_rate: 4, max_rate: 4, base_rate_basis: "advertised_base_rate", max_rate_basis: "advertised_max_rate"}}]},
    {id: "fss:rent:020000:202610:0010001:10561", idx: 0, dataset: "loan", institution_id: "0010001", disclosure_id: "fss:rent:020000:202610:0010001:10561:202610", product_type_name: "전세자금대출", props: {product_name: "우리전세론(주택금융보증)", product_code: "10561", join_method: ["영업점", "모집인"]}, join_method_json: "[\"영업점\",\"모집인\"]", disclosure: {product_id: "fss:rent:020000:202610:0010001:10561", disclosure_month: "202610", disclosure_start_date: "2026-10-20", disclosure_end_date: "2027-10-19", disclosure_end_date_status: "present"}, rates: [{rate_id: "fss:rent:020000:202610:0010001:10561:202610:C:D", idx: 0, props: {rate_type_code: "C", rate_type: "변동금리", repayment_type_code: "D", repayment_type: "분할상환방식", min_rate: 4.04, max_rate: 4.74, average_rate_status: "not_provided", min_rate_basis: "advertised_range", average_rate_basis: "average_new_loans", max_rate_basis: "advertised_range"}}, {rate_id: "fss:rent:020000:202610:0010001:10561:202610:F:D", idx: 1, props: {rate_type_code: "F", rate_type: "고정금리", repayment_type_code: "D", repayment_type: "분할상환방식", min_rate: 5.39, max_rate: 6.09, average_rate_status: "not_provided", min_rate_basis: "advertised_range", average_rate_basis: "average_new_loans", max_rate_basis: "advertised_range"}}, {rate_id: "fss:rent:020000:202610:0010001:10561:202610:C:S", idx: 2, props: {rate_type_code: "C", rate_type: "변동금리", repayment_type_code: "S", repayment_type: "만기일시상환방식", min_rate: 4.04, max_rate: 4.74, average_rate: 4.29, average_rate_status: "present", min_rate_basis: "advertised_range", average_rate_basis: "average_new_loans", max_rate_basis: "advertised_range"}}, {rate_id: "fss:rent:020000:202610:0010001:10561:202610:F:S", idx: 3, props: {rate_type_code: "F", rate_type: "고정금리", repayment_type_code: "S", repayment_type: "만기일시상환방식", min_rate: 5.39, max_rate: 6.09, average_rate: 5.38, average_rate_status: "present", min_rate_basis: "advertised_range", average_rate_basis: "average_new_loans", max_rate_basis: "advertised_range"}}]},
    {id: "fss:rent:020000:202610:0010001:10562", idx: 1, dataset: "loan", institution_id: "0010001", disclosure_id: "fss:rent:020000:202610:0010001:10562:202610", product_type_name: "전세자금대출", props: {product_name: "우리전세론(서울보증)", product_code: "10562", join_method: ["영업점", "모집인"]}, join_method_json: "[\"영업점\",\"모집인\"]", disclosure: {product_id: "fss:rent:020000:202610:0010001:10562", disclosure_month: "202610", disclosure_start_date: "2026-10-20", disclosure_end_date: "2027-10-19", disclosure_end_date_status: "present"}, rates: [{rate_id: "fss:rent:020000:202610:0010001:10562:202610:C:D", idx: 4, props: {rate_type_code: "C", rate_type: "변동금리", repayment_type_code: "D", repayment_type: "분할상환방식", min_rate: 4, max_rate: 4.7, average_rate: 4.11, average_rate_status: "present", min_rate_basis: "advertised_range", average_rate_basis: "average_new_loans", max_rate_basis: "advertised_range"}}, {rate_id: "fss:rent:020000:202610:0010001:10562:202610:F:D", idx: 5, props: {rate_type_code: "F", rate_type: "고정금리", repayment_type_code: "D", repayment_type: "분할상환방식", min_rate: 5.3, max_rate: 6, average_rate_status: "not_provided", min_rate_basis: "advertised_range", average_rate_basis: "average_new_loans", max_rate_basis: "advertised_range"}}, {rate_id: "fss:rent:020000:202610:0010001:10562:202610:C:S", idx: 6, props: {rate_type_code: "C", rate_type: "변동금리", repayment_type_code: "S", repayment_type: "만기일시상환방식", min_rate: 4.1, max_rate: 4.8, average_rate: 4.29, average_rate_status: "present", min_rate_basis: "advertised_range", average_rate_basis: "average_new_loans", max_rate_basis: "advertised_range"}}, {rate_id: "fss:rent:020000:202610:0010001:10562:202610:F:S", idx: 7, props: {rate_type_code: "F", rate_type: "고정금리", repayment_type_code: "S", repayment_type: "만기일시상환방식", min_rate: 5.4, max_rate: 6.1, average_rate_status: "not_provided", min_rate_basis: "advertised_range", average_rate_basis: "average_new_loans", max_rate_basis: "advertised_range"}}]},
    {id: "fss:rent:020000:202610:0010002:SC002013SC002003", idx: 2, dataset: "loan", institution_id: "0010002", disclosure_id: "fss:rent:020000:202610:0010002:SC002013SC002003:202610", product_type_name: "전세자금대출", props: {product_name: "전세담보대출", product_code: "SC002013SC002003", join_method: ["영업점", "스마트폰"]}, join_method_json: "[\"영업점\",\"스마트폰\"]", disclosure: {product_id: "fss:rent:020000:202610:0010002:SC002013SC002003", disclosure_month: "202610", disclosure_start_date: "2026-10-19", disclosure_end_date_status: "not_provided"}, rates: [{rate_id: "fss:rent:020000:202610:0010002:SC002013SC002003:202610:C:S", idx: 8, props: {rate_type_code: "C", rate_type: "변동금리", repayment_type_code: "S", repayment_type: "만기일시상환방식", min_rate: 4.94, max_rate: 5.34, average_rate: 5.15, average_rate_status: "present", min_rate_basis: "advertised_range", average_rate_basis: "average_new_loans", max_rate_basis: "advertised_range"}}]},
    {id: "fss:rent:020000:202610:0010016:20460801000001001", idx: 3, dataset: "loan", institution_id: "0010016", disclosure_id: "fss:rent:020000:202610:0010016:20460801000001001:202610", product_type_name: "전세자금대출", props: {product_name: "DGB 전세자금대출", product_code: "20460801000001001", join_method: ["영업점", "모집인"]}, join_method_json: "[\"영업점\",\"모집인\"]", disclosure: {product_id: "fss:rent:020000:202610:0010016:20460801000001001", disclosure_month: "202610", disclosure_start_date: "2026-10-20", disclosure_end_date: "2026-11-30", disclosure_end_date_status: "present"}, rates: [{rate_id: "fss:rent:020000:202610:0010016:20460801000001001:202610:C:S", idx: 9, props: {rate_type_code: "C", rate_type: "변동금리", repayment_type_code: "S", repayment_type: "만기일시상환방식", min_rate: 5.82, max_rate: 5.82, average_rate: 4.87, average_rate_status: "present", min_rate_basis: "advertised_range", average_rate_basis: "average_new_loans", max_rate_basis: "advertised_range"}}]},
    {id: "fss:rent:020000:202610:0010017:1029", idx: 7, dataset: "loan", institution_id: "0010017", disclosure_id: "fss:rent:020000:202610:0010017:1029:202610", product_type_name: "전세자금대출", props: {product_name: "BNK전세안심대출", product_code: "1029", join_method: ["영업점", "모집인"]}, join_method_json: "[\"영업점\",\"모집인\"]", disclosure: {product_id: "fss:rent:020000:202610:0010017:1029", disclosure_month: "202610", disclosure_start_date: "2026-10-06", disclosure_end_date_status: "not_provided"}, rates: [{rate_id: "fss:rent:020000:202610:0010017:1029:202610:C:D", idx: 13, props: {rate_type_code: "C", rate_type: "변동금리", repayment_type_code: "D", repayment_type: "분할상환방식", min_rate: 4.39, max_rate: 5.19, average_rate_status: "not_provided", min_rate_basis: "advertised_range", average_rate_basis: "average_new_loans", max_rate_basis: "advertised_range"}}, {rate_id: "fss:rent:020000:202610:0010017:1029:202610:F:D", idx: 14, props: {rate_type_code: "F", rate_type: "고정금리", repayment_type_code: "D", repayment_type: "분할상환방식", min_rate: 5.51, max_rate: 6.31, average_rate_status: "not_provided", min_rate_basis: "advertised_range", average_rate_basis: "average_new_loans", max_rate_basis: "advertised_range"}}, {rate_id: "fss:rent:020000:202610:0010017:1029:202610:C:S", idx: 15, props: {rate_type_code: "C", rate_type: "변동금리", repayment_type_code: "S", repayment_type: "만기일시상환방식", min_rate: 4.39, max_rate: 5.19, average_rate: 4.4, average_rate_status: "present", min_rate_basis: "advertised_range", average_rate_basis: "average_new_loans", max_rate_basis: "advertised_range"}}, {rate_id: "fss:rent:020000:202610:0010017:1029:202610:F:S", idx: 16, props: {rate_type_code: "F", rate_type: "고정금리", repayment_type_code: "S", repayment_type: "만기일시상환방식", min_rate: 5.51, max_rate: 6.31, average_rate: 5.84, average_rate_status: "present", min_rate_basis: "advertised_range", average_rate_basis: "average_new_loans", max_rate_basis: "advertised_range"}}]},
    {id: "fss:rent:050000:202610:0010594:ABLKeymoney1", idx: 50, dataset: "loan", institution_id: "0010594", disclosure_id: "fss:rent:050000:202610:0010594:ABLKeymoney1:202610", product_type_name: "전세자금대출", props: {product_name: "ABL전세자금대출", product_code: "ABLKeymoney1", join_method: ["영업점", "모집인"]}, join_method_json: "[\"영업점\",\"모집인\"]", disclosure: {product_id: "fss:rent:050000:202610:0010594:ABLKeymoney1", disclosure_month: "202610", disclosure_start_date: "2026-10-16", disclosure_end_date_status: "not_provided"}, rates: [{rate_id: "fss:rent:050000:202610:0010594:ABLKeymoney1:202610:F:S", idx: 96, props: {rate_type_code: "F", rate_type: "고정금리", repayment_type_code: "S", repayment_type: "만기일시상환방식", min_rate: 5.1, max_rate: 5.2, average_rate: 4.74, average_rate_status: "present", min_rate_basis: "advertised_range", average_rate_basis: "average_new_loans", max_rate_basis: "advertised_range"}}]}
  ] AS row
  MATCH (i:Institution {institution_id: row.institution_id})
  MERGE (p:FinancialProduct {product_id: row.id})
  SET p += row.props
  MERGE (t:ProductType {product_type_code: row.dataset})
  SET t.product_type_name = row.product_type_name
  MERGE (d:ProductDisclosure {disclosure_id: row.disclosure_id})
  SET d += row.disclosure,
      d.disclosure_start_date = date(row.disclosure.disclosure_start_date),
      d.disclosure_end_date = date(row.disclosure.disclosure_end_date)
  MERGE (p)-[:OFFERED_BY]->(i)
  MERGE (p)-[:HAS_PRODUCT_TYPE]->(t)
  MERGE (p)-[:HAS_DISCLOSURE]->(d)
  WITH row, p, d,
       CASE row.dataset
         WHEN 'deposit' THEN 'FSS FinLife depositProductsSearch'
         WHEN 'savings' THEN 'FSS FinLife savingProductsSearch'
         ELSE 'FSS FinLife rentHouseLoanProductsSearch'
       END AS origin_name
  FOREACH (field IN [k IN ["join_method", "special_condition", "min_subscription_amount_krw", "additional_note", "eligible_member"] WHERE row.props[k] IS NOT NULL] |
    MERGE (e:Evidence {evidence_id: row.dataset + '|' + row.id + '|' + field + '|processed'})
    SET e.source_name = origin_name,
        e.source_dataset = row.dataset,
        e.source_file = 'data/processed/' + row.dataset + '_products.json',
        e.source_record_key = row.id,
        e.source_field = field,
        e.supports_property = field,
        e.source_value = CASE field WHEN 'join_method' THEN row.join_method_json ELSE row.props[field] END,
        e.source_locator = '/records/' + toString(row.idx) + '/' + field
    MERGE (p)-[:SUPPORTED_BY]->(e)
  )
  WITH row, d, origin_name
  CALL (row, d, origin_name) {
    UNWIND row.rates AS option
    MERGE (r:RateOption {rate_option_id: option.rate_id})
    SET r += option.props,
        r.base_rate = toFloat(option.props.base_rate),
        r.min_rate = toFloat(option.props.min_rate),
        r.max_rate = toFloat(option.props.max_rate),
        r.average_rate = toFloat(option.props.average_rate)
    MERGE (d)-[:HAS_RATE_OPTION]->(r)
    FOREACH (field IN [k IN ["base_rate", "min_rate", "max_rate", "average_rate"] WHERE option.props[k] IS NOT NULL] |
      MERGE (e:Evidence {evidence_id: row.dataset + '|' + option.rate_id + '|' + field + '|processed'})
      SET e.source_name = origin_name,
          e.source_dataset = row.dataset,
          e.source_file = 'data/processed/' + row.dataset + '_rates.json',
          e.source_record_key = option.rate_id,
          e.source_field = field,
          e.supports_property = field,
          e.source_value = option.props[field],
          e.source_locator = '/records/' + toString(option.idx) + '/' + field
      MERGE (r)-[:SUPPORTED_BY]->(e)
    )
    RETURN count(*) AS linked_rates
  }
  RETURN count(*) AS financial_products, sum(linked_rates) AS rate_options
}
CALL () {
  UNWIND [
    {id: "20261113005400214853", idx: 0, institution_id: "6130000", regions: ["12110", "12130", "12150", "12170", "12190", "12710", "12720", "12730", "12740", "12750", "12760", "12770", "12780", "12790", "12800", "12810", "12820", "12830", "12840", "12850", "12860", "12870"], props: {policy_name: "2026년 전남청년미래센터 가족돌봄청(소)년 자기돌봄비 지원", policy_description: "가족돌봄으로 인해 미래 준비에 어려움을 겪는 가족돌봄청(소)년에게 경제적 지원을 제공하여 자기계발 및 성장 기회를 제공하고자 합니다.", application_period_status: "unknown", application_method: "온라인 신청> 참여요건 확인> 대상자 선정 안내 >\n자기돌봄계획서 작성 > 지원금 지급", min_age: 13, max_age: 35, age_limit_flag: "Y"}, benefit_id: "20261113005400214853:001", benefit: {benefit_index: 1, description: "1회 200만원 우리카드 선포인트 지급\n지급일로부터 1년간 사용가능", delivery_method: "0042005"}},
    {id: "20261112005400214840", idx: 4, institution_id: "4530246", regions: ["44825"], props: {policy_name: "출산가정 산후조리비용 지원", policy_description: "출산가정 대상 산후조리비용 지원", application_period: "20260101 ~ 20261231", application_period_status: "present", application_start_date: "2026-01-01", application_end_date: "2026-12-31", application_method: "행정복지센터 방문(출생신고시 출산서비스 통합처리신청)", min_age: 0, max_age: 0, age_limit_flag: "Y"}, benefit_id: "20261112005400214840:001", benefit: {benefit_index: 1, description: "관내 산후조리원 이용(100만원), 관외 산후조리원 이용 및 미이용자(40만원) 지원", delivery_method: "0042006"}},
    {id: "20261111005400214830", idx: 12, institution_id: "4520385", regions: ["44200"], props: {policy_name: "아산시 청년의 날 행사", policy_description: "법정기념일인 청년의 날(9월 셋째주 토요일)을 기념하여, 청년 문화 향유 기회 확대 및 청년 소통의 장 마련", application_period: "20260919 ~ 20260919", application_period_status: "present", application_start_date: "2026-09-19", application_end_date: "2026-09-19", application_method: "해당없음", min_age: 0, max_age: 0, age_limit_flag: "Y"}, benefit_id: "20261111005400214830:001", benefit: {benefit_index: 1, description: "기념식, 토크 콘서트, 뮤직 페스티벌, 부대 행사 등", delivery_method: "0042002"}},
    {id: "20261111005400114819", idx: 23, institution_id: null, regions: ["44825"], props: {policy_name: "지역특화 임대형 스마트팜", policy_description: "스마트팜에 도전하는 청년들이 적정한 임차료로 창농할 수 있도록 임대형 스마트팜 조성", application_period_status: "unknown", application_method: "27년 하반기 모집 예정", min_age: 18, max_age: 40, income_condition_note: "-", age_limit_flag: "Y"}, benefit_id: "20261111005400114819:001", benefit: {benefit_index: 1, description: "임대형 스마트팜 단지 ①부지 기반조성, ②온실, ③에너지시설(공기열) \n\n❍ 스마트팜 시설 임대 : 정부와 지자체가 조성한 온실 및 재배시설을 청년농업인이 임대해 활용 가능\n\n❍ 영농 기반 제공 : 스마트팜 온실, 부지 기반시설, 에너지 공급시설 등 재배에 필요한 기반을 갖춘 시설을 이용 가능\n\n❍ 초기 투자 부담 완화 : 본인이 직접 온실을 신축하는 데 드는 큰 초기 시설 투자비를 줄이고, 재배와 농장 운영 경험을 쌓기 가능", delivery_method: "0042001"}},
    {id: "20261111005400214817", idx: 25, institution_id: "4520385", regions: ["44200"], props: {policy_name: "청년내일카드 사업", policy_description: "관내 중소·중견기업에 신규 입사한 아산시 거주 청년(만 18~39세) 및 쉼표(고립·은둔) 청년에게 6개월간 월 25만원(총 150만원)을 지원(입사 7~12개월차 지원)", application_period: "20260101 ~ 20261231", application_period_status: "present", application_start_date: "2026-01-01", application_end_date: "2026-12-31", application_method: "온라인", min_age: 18, max_age: 39, income_condition_note: "(기업재직청년) 기준 중위소득 150%이하인 자로 월 평균 보수액이 3,846,357원 이하 근로자", application_url: "https://www.asan.go.kr/naeil/", age_limit_flag: "Y"}, benefit_id: "20261111005400214817:001", benefit: {benefit_index: 1, description: "1인당 150만원(6개월 간 매월 최대 25만원 지원)\n(기업재직청년) 근속 7개월~12개월\n(고립은둔청년) 쉼표청년지원사업 6개월(사업참여율 80%이상)", delivery_method: "0042006"}},
    {id: "20261109005400214804", idx: 33, institution_id: "6130000", regions: ["12800"], props: {policy_name: "영암군 청년 자격증 응시료 지원사업 11월 모집", policy_description: "청년의 응시료 부담을 완화하기 위해 연 최대 10만원까지 어학, 한국사, 국가공인자격증 응시료 실비 지원", application_period: "20261101 ~ 20261115", application_period_status: "present", application_start_date: "2026-11-01", application_end_date: "2026-11-15", application_method: "방문∙이메일 신청 → 서류심사 → 대상자 선정 및 통보 → 지원금 지급", min_age: 19, max_age: 50, age_limit_flag: "Y"}, benefit_id: "20261109005400214804:001", benefit: {benefit_index: 1, description: "2026.01.01. 이후 시행된 어학, 한국사, 국가공인자격증 시험 응시료 연간 최대 10만원 실비 지원", delivery_method: "0042005"}},
    {id: "20261021005400214249", idx: 491, institution_id: null, regions: ["12110", "12130", "12150", "12170", "12190", "12710", "12720", "12730", "12740", "12750", "12760", "12770", "12780", "12790", "12800", "12810", "12820", "12830", "12840", "12850", "12860", "12870"], props: {policy_name: "청년 해외취업 지원", policy_description: "해외 취업 기회제공으로 청년 고용과 국제적 역량을 갖춘 글로벌 인재양성을 지원합니다.", application_period: "~", application_period_status: "present", application_method: "1. 모집공고 확인\n2. 참여신청\n3. 서류심사\n4. 면접심사\n5. 최종선정\n6. 프로그램 참여", min_age: 19, max_age: 34, age_limit_flag: "N"}, benefit_id: "20261021005400214249:001", benefit: {benefit_index: 1, description: "미국 등 채용형 인턴 해외취업 프로그램 지원\n - 해외 인턴취업을 위한 외국어 교육, 비자발급, 항공료, 보험, 기업매칭 등 지원", delivery_method: "0042002"}},
    {id: "20261021005400214166", idx: 571, institution_id: "6114555", regions: ["11110", "11140", "11170", "11200", "11215", "11230", "11260", "11290", "11305", "11320", "11350", "11380", "11410", "11440", "11470", "11500", "11530", "11545", "11560", "11590", "11620", "11650", "11680", "11710", "11740"], props: {policy_name: "2026 서울형 강소기업 육성 지원", policy_description: "청년 일자리창출 확대 및 일생활균형 조직문화, 복지혜택이 우수한 서울시 소재 중소기업 발굴", application_period_status: "unknown", application_method: "모집공고→정량심사→면접심사→최종선정", min_age: 18, max_age: 39, income_condition_note: "정규직 채용 후 12개월 만근", application_url: "https://youth.seoul.go.kr/content.do?key=2310100029", age_limit_flag: "Y"}, benefit_id: "20261021005400214166:001", benefit: {benefit_index: 1, description: "청년 정규직 채용 및 12개월 만근 시 근무환경개선금 지급(기업당 3명, 최대 4,500만원)", delivery_method: "0042006"}},
    {id: "20261006005400213910", idx: 816, institution_id: null, regions: ["51130"], props: {policy_name: "청년 우울증 치료비 지원 추가 모집 공고", policy_description: "취업 스트레스, 사회적 고립 등으로 마음의 병을 앓고 있는 청년들에게 치유의 기회 제공", application_period: "20261006 ~ 20261023", application_period_status: "present", application_start_date: "2026-10-06", application_end_date: "2026-10-23", application_method: "○ 접수기간: 2026. 10. 6.(화) 09:00 ~ 2026. 10. 23.(금) 18:00\n○ 접수방법\n -원주시 청년지원센터 홈페이지 내 프로그램 신청의 네이버폼 제출 ※ 10. 23.(금) 18:00 까지 접수 가능\n※ 제출서류의 허위기재, 기재사항 착오 및 누락, 연락 불능 등으로 인한 불이익은 지원자의 책임으로 함", min_age: 18, max_age: 39, application_url: "https://www.wonju.go.kr/wjyouth/viewTnWjyouthProgrmU.do?progrmNo=71&key=5942", age_limit_flag: "N"}, benefit_id: "20261006005400213910:001", benefit: {benefit_index: 1, description: "-관내 정신건강의학과 전문의에 의한 치료비, 약제비에 소요되는 외래 본인일부부담금(외래비)\n-1인 1년 최대 400,000원 / 실비지원, 최대 2년차까지 지원", delivery_method: "0042013"}},
    {id: "20260504005400213069", idx: 1578, institution_id: "4620136", regions: ["44825"], props: {policy_name: "태안 청년네트워크 운영", policy_description: "청년 문제 해결을 위한 의제와 정책을 발굴하고 실현하기 위해 청년 참여를 기반으로 한 청년 네트워크 운영", application_period: "20251201 ~ 20271231", application_period_status: "present", application_start_date: "2025-12-01", application_end_date: "2027-12-31", application_method: "태안군 홈페이지 공고(공개모집)", min_age: 18, max_age: 45, age_limit_flag: "Y"}, benefit_id: "20260504005400213069:001", benefit: {benefit_index: 1, description: "청년네트워크 참석 실비 및 급·간식 제공", delivery_method: "0042001"}},
    {id: "20260429005400212931", idx: 1712, institution_id: "6130000", regions: ["12270"], props: {policy_name: "[남구] 월간 청년밋업 강연(1월)", policy_description: "청년들을 위한 재테크 강연\r\n○ 일시/장소: 2026. 1. 28.(수) 14:00~17:00 / 남구청 8층 대회의실\r\n○ 추진내용: 청년 눈높이에 맞는 현실 기반 금융·경제 교육프로그램 실시\r\n○ 대    상: 남구 청년네트워크 및 지역 청년 50여 명\r\n○ 강    사\r\n 1) 곽지현 (‘생활의 달인’, ‘유퀴즈’ 등 프로그램 다수 출연)\r\n  - 강의주제: 절약과 저축으로 시작하는 재테크 첫걸음\r\n 2) 김잔잔 (구독자 17.5만명 금융분야 유튜브 크리에이터)\r\n  - 강의주제: 원숭이도 따라하는 재테크", application_period_status: "unknown", application_method: "https://naver.me/xydMbCD8", min_age: 0, application_url: "https://naver.me/xydMbCD8", age_limit_flag: "Y"}, benefit_id: "20260429005400212931:001", benefit: {benefit_index: 1, description: "❍ (일    시) 2026. 1. 28.(수) 14:00 ~ 17:00\r\n❍ (장    소) 남구청 8층 대회의실\r\n❍ (대    상) 남구 청년네트워크 및 지역 청년 50여 명\r\n❍ (내    용) 청년 맞춤형 금융·재테크·저축 관리 교육 실시(제1회)\r\n❍ (추진방법) 강연·행사 전문업체 용역을 통한 강사 섭외 및 행사운영\r\n❍ (강 연 자)\r\n 1) 곽지현 강사 (‘생활의 달인’, ‘유퀴즈’ 등 프로그램 다수 출연)\r\n   - 강의내용: 절약과 저축으로 시작하는 재테크 첫걸음(짠테크 꿀팁 5가지)\r\n 2) 김잔잔 대표 (마음편한재테크 대표, 구독자 17.5만명 재테크 유튜버)\r\n   - 강의내용: 원숭이도 따라하는 재테크(예금부터 주식까지 딱 ‘이것만’하세요)", delivery_method: "0042005"}},
    {id: "20251111005400211842", idx: 2695, institution_id: "4620136", regions: ["44825"], props: {policy_name: "태안 청년 창업 지원", policy_description: "청년의 일자리와 설자리 제공으로 지역 청년의 정착과 외부 청년의 유입을 통한 지역활력 도모", application_period: "20250101 ~ 20251231", application_period_status: "present", application_start_date: "2025-01-01", application_end_date: "2025-12-31", min_age: 18, max_age: 45, age_limit_flag: "N"}, benefit_id: "20251111005400211842:001", benefit: {benefit_index: 1, description: "입주기업 사업화 지원, 창업상담 및 교육 등", delivery_method: "0042006"}}
  ] AS row
  MERGE (q:YouthPolicy {policy_id: row.id})
  SET q += row.props,
      q.application_start_date = date(row.props.application_start_date),
      q.application_end_date = date(row.props.application_end_date)
  WITH row, q
  OPTIONAL MATCH (i:Institution {institution_id: row.institution_id})
  FOREACH (_ IN CASE WHEN i IS NULL THEN [] ELSE [1] END |
    MERGE (q)-[:OPERATED_BY]->(i)
  )
  FOREACH (code IN row.regions |
    MERGE (r:Region {region_code: code})
    MERGE (q)-[:APPLIES_TO]->(r)
  )
  MERGE (b:Benefit {benefit_id: row.benefit_id})
  SET b += row.benefit
  MERGE (q)-[:HAS_BENEFIT]->(b)
  FOREACH (field IN [k IN ["application_period", "application_start_date", "application_end_date", "application_method", "min_age", "max_age", "income_condition_note", "application_url"] WHERE row.props[k] IS NOT NULL] |
    MERGE (e:Evidence {evidence_id: 'youth_policy|' + row.id + '|' + field + '|processed'})
    SET e.source_name = '청년정책 API',
        e.source_dataset = 'youth_policy',
        e.source_file = 'data/processed/youth_policy.json',
        e.source_record_key = row.id,
        e.source_field = field,
        e.supports_property = field,
        e.source_value = row.props[field],
        e.source_locator = '/records/' + toString(row.idx) + '/' + field
    MERGE (q)-[:SUPPORTED_BY]->(e)
  )
  FOREACH (field IN [k IN ['description', 'delivery_method'] WHERE row.benefit[k] IS NOT NULL] |
    MERGE (e:Evidence {evidence_id: 'youth_policy|' + row.id + '|' + field + '|processed'})
    SET e.source_name = '청년정책 API',
        e.source_dataset = 'youth_policy',
        e.source_file = 'data/processed/youth_policy.json',
        e.source_record_key = row.id,
        e.source_field = CASE field WHEN 'description' THEN 'support_content' ELSE 'policy_provision_method_code' END,
        e.supports_property = field,
        e.source_value = row.benefit[field],
        e.source_locator = '/records/' + toString(row.idx) + '/' +
          CASE field WHEN 'description' THEN 'support_content' ELSE 'policy_provision_method_code' END
    MERGE (b)-[:SUPPORTED_BY]->(e)
  )
  RETURN count(*) AS youth_policies
}
RETURN financial_products + youth_policies AS sample_records,
       financial_products, youth_policies, rate_options, institutions;
```

</details>

<a id="source-embed-generate" name="source-embed-generate"></a>

#### `embed_youth_policy.py`

저장소 경로는 `scripts/embed_youth_policy.py`입니다.

<details>
<summary>전체 코드 펼치기</summary>

```python
#!/usr/bin/env python3
"""청년정책의 이름·설명·지원 내용을 통합 임베딩하여 별도 JSON에 저장한다.

scripts/에 배치하며, 실행 위치와 무관하게 프로젝트의 data/processed와
backend/.env를 참조한다. 원본 JSON은 수정하지 않는다. 배치별 SQLite 캐시로
중단 후 재실행 및 정책 변경 시 필요한 텍스트만 다시 임베딩할 수 있다.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import sqlite3
import sys
import tempfile
from contextlib import closing
from pathlib import Path
from typing import Any, Iterator

PROJECT_ROOT = Path(__file__).resolve().parents[1]
MODEL = "text-embedding-3-small"
DIMENSIONS = 1536
BATCH_SIZE = 64
PRICE_PER_MILLION_TOKENS = 0.02
FIELDS = (
    ("policy_name", "정책명"),
    ("policy_description", "정책 설명"),
    ("support_content", "지원 내용"),
)
EMBEDDING_FIELDS = ("semantic_embedding", "embedding_model", "embedding_hash")


def build_embedding_text(record: dict[str, Any]) -> str:
    """정해진 세 필드만 결합하고 원문 내부의 숫자·부정 표현은 보존한다."""
    parts = []
    for key, label in FIELDS:
        value = record.get(key)
        if value is None:
            continue
        if not isinstance(value, str):
            raise ValueError(f"{record.get('policy_id')}: {key} 값이 문자열이 아닙니다.")
        if value.strip():
            parts.append(f"{label}: {value.strip()}")
    return "\n".join(parts)


def text_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def load_payload(path: Path) -> dict[str, Any]:
    with path.open(encoding="utf-8-sig") as f:
        payload = json.load(f)
    if not isinstance(payload, dict) or not isinstance(payload.get("records"), list):
        raise ValueError('입력 JSON은 {"records": [...]} 형식이어야 합니다.')
    if not payload["records"]:
        raise ValueError("정책 레코드가 없습니다.")
    seen = set()
    for record in payload["records"]:
        if not isinstance(record, dict):
            raise ValueError("정책 레코드가 JSON 객체가 아닙니다.")
        pid = record.get("policy_id")
        if not isinstance(pid, str) or not pid.strip() or pid in seen:
            raise ValueError(f"누락되었거나 중복된 policy_id: {pid!r}")
        seen.add(pid)
    return payload


def prepare(records: list[dict[str, Any]]) -> tuple[list[str | None], dict[str, str]]:
    """각 레코드의 해시와 중복 제거된 입력을 생성한다."""
    hashes = []
    unique = {}
    for record in records:
        text = build_embedding_text(record)
        if not text:
            hashes.append(None)
            continue
        digest = text_hash(text)
        hashes.append(digest)
        unique.setdefault(digest, text)
    return hashes, unique


def input_size(text: str) -> int:
    # UTF-8 바이트 수는 일반 BPE 토큰 수에 대한 보수적인 상한으로 사용한다.
    # 현재 데이터는 이 상한만으로도 모든 입력이 제한 이내인지 확인 가능하다.
    size = len(text.encode("utf-8"))
    if size > 8192:
        raise ValueError(
            f"입력의 UTF-8 크기({size:,} bytes)가 보수적 한도 8,192를 초과했습니다. "
            "해당 정책의 실제 토큰 수를 확인 후 처리 방식을 결정하세요. "
            "원문을 임의로 자르지 않습니다."
        )
    return size


def make_batches(items: list[tuple[str, str]], batch_size: int) -> Iterator[list[tuple[str, str]]]:
    """개별 입력 및 요청 전체 크기를 제한하며 원문을 임의로 자르지 않는다."""
    batch = []
    total = 0
    for item in items:
        size = input_size(item[1])
        if batch and (len(batch) >= batch_size or total + size > 300_000):
            yield batch
            batch, total = [], 0
        batch.append(item)
        total += size
    if batch:
        yield batch


def valid_vector(vector: Any) -> bool:
    return (
        isinstance(vector, list)
        and len(vector) == DIMENSIONS
        and all(type(x) in (float, int) and math.isfinite(x) for x in vector)
        and any(x != 0 for x in vector)
    )


def open_cache(path: Path) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=30)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS embeddings (
            model TEXT NOT NULL,
            dimensions INTEGER NOT NULL,
            text_hash TEXT NOT NULL,
            vector_json TEXT NOT NULL,
            PRIMARY KEY (model, dimensions, text_hash)
        )
    """)
    conn.commit()
    return conn


def get_cached_vector(conn: sqlite3.Connection, digest: str) -> list[float] | None:
    row = conn.execute(
        "SELECT vector_json FROM embeddings WHERE model=? AND dimensions=? AND text_hash=?",
        (MODEL, DIMENSIONS, digest),
    ).fetchone()
    if row is None:
        return None
    try:
        vector = json.loads(row[0])
    except (TypeError, ValueError):
        return None
    return vector if valid_vector(vector) else None


def make_client(root: Path) -> Any:
    """기존 백엔드 환경변수를 사용하며 실제 API 호출이 필요한 경우에만 로드한다."""
    try:
        from dotenv import load_dotenv
        from openai import OpenAI
    except ImportError as exc:
        raise RuntimeError(
            "backend 가상환경에 openai, python-dotenv를 설치해 주세요. "
            "backend 폴더에서 uv add openai"
        ) from exc
    load_dotenv(root / "backend" / ".env", override=False)
    load_dotenv(root / ".env", override=False)
    if not os.getenv("OPENAI_API_KEY", "").strip():
        raise RuntimeError("backend/.env 또는 환경변수에 OPENAI_API_KEY가 필요합니다.")
    return OpenAI(max_retries=4, timeout=90.0)


def request_batch(client: Any, batch: list[tuple[str, str]]) -> tuple[list[tuple[str, int, str, str]], int]:
    response = client.embeddings.create(
        model=MODEL,
        dimensions=DIMENSIONS,
        encoding_format="float",
        input=[text for _, text in batch],
    )
    by_index = {item.index: item.embedding for item in response.data}
    if len(response.data) != len(batch) or set(by_index) != set(range(len(batch))):
        raise RuntimeError("API 응답의 벡터 개수 또는 인덱스가 입력과 일치하지 않습니다.")
    rows = []
    for index, (digest, _) in enumerate(batch):
        vector = by_index[index]
        if not valid_vector(vector):
            raise RuntimeError(f"유효하지 않은 임베딩 응답: {digest[:12]}")
        rows.append((MODEL, DIMENSIONS, digest, json.dumps(vector, separators=(",", ":"), allow_nan=False)))
    return rows, int(response.usage.total_tokens)


def fill_cache(conn: sqlite3.Connection, pending: list[tuple[str, str]], batch_size: int, client: Any) -> int:
    """배치가 성공할 때마다 저장하여 중단된 작업을 이어서 실행할 수 있다."""
    done = tokens = 0
    for batch in make_batches(pending, batch_size):
        rows, used = request_batch(client, batch)
        with conn:
            conn.executemany("INSERT OR REPLACE INTO embeddings VALUES (?, ?, ?, ?)", rows)
        done += len(batch)
        tokens += used
        print(f"[임베딩] 신규 {done:,}/{len(pending):,}개 | 누적 API 토큰 {tokens:,}", flush=True)
    return tokens


def write_output(output: Path, payload: dict[str, Any], hashes: list[str | None], conn: sqlite3.Connection) -> None:
    """전체 기존 속성을 유지하고, 파일 작성이 끝난 뒤 원자적으로 결과를 교체한다."""
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", newline="\n", dir=output.parent,
            prefix=f".{output.name}.", suffix=".tmp", delete=False,
        ) as f:
            temporary = Path(f.name)
            f.write("{\n")
            for key_index, (key, value) in enumerate(payload.items()):
                if key_index:
                    f.write(",\n")
                f.write(json.dumps(key, ensure_ascii=False) + ": ")
                if key != "records":
                    json.dump(value, f, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
                    continue
                f.write("[\n")
                for index, (record, digest) in enumerate(zip(value, hashes, strict=True)):
                    augmented = {k: v for k, v in record.items() if k not in EMBEDDING_FIELDS}
                    if digest is not None:
                        vector = get_cached_vector(conn, digest)
                        if vector is None:
                            raise RuntimeError(f"캐시 벡터 누락: {record['policy_id']}")
                        augmented.update(semantic_embedding=vector, embedding_model=MODEL, embedding_hash=digest)
                    if index:
                        f.write(",\n")
                    json.dump(augmented, f, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
                f.write("\n]")
            f.write("\n}\n")
        os.replace(temporary, output)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def run(input_path: Path, output_path: Path, cache_path: Path, *, root: Path = PROJECT_ROOT,
        batch_size: int = BATCH_SIZE, limit: int | None = None, dry_run: bool = False,
        client: Any = None) -> None:
    if not 1 <= batch_size <= 2048:
        raise ValueError("배치 크기는 1~2048이어야 합니다.")
    if limit is not None and limit <= 0:
        raise ValueError("--limit은 양수여야 합니다.")
    if len({input_path.resolve(), output_path.resolve(), cache_path.resolve()}) != 3:
        raise ValueError("입력·출력·캐시 경로는 서로 달라야 합니다.")

    payload = load_payload(input_path)
    if limit is not None:
        payload["records"] = payload["records"][:limit]
    hashes, unique = prepare(payload["records"])
    # 모든 입력을 API 호출 전에 검사한다. 실패 시 일부만 과금되는 상황을 방지한다.
    sizes = [input_size(text) for text in unique.values()]
    nonempty = sum(digest is not None for digest in hashes)
    print(f"입력: {input_path}\n출력: {output_path}\n모델: {MODEL} / {DIMENSIONS}차원")
    print(f"정책 {len(hashes):,}개 | 대상 {nonempty:,}개 | 고유 텍스트 {len(unique):,}개 | 빈 텍스트 {len(hashes) - nonempty:,}개")
    print(f"중복 제거: {nonempty - len(unique):,}개 | 고유 입력 UTF-8 크기: {sum(sizes):,} bytes | 최대: {max(sizes, default=0):,} bytes")
    if dry_run:
        print("[DRY RUN] API 호출·파일 생성 없이 입력 검사만 완료했습니다.")
        if unique:
            print("\n[첫 번째 임베딩 입력 예시]\n" + next(iter(unique.values())))
        return

    with closing(open_cache(cache_path)) as conn:
        pending = [(digest, text) for digest, text in unique.items() if get_cached_vector(conn, digest) is None]
        print(f"캐시 재사용: {len(unique) - len(pending):,}개 | 신규 API 입력: {len(pending):,}개")
        # 토큰 수가 아니라 보수적인 UTF-8 바이트 상한을 사용한다.
        cost_upper = sum(input_size(text) for _, text in pending) * PRICE_PER_MILLION_TOKENS / 1_000_000
        print(f"신규 임베딩 입력 비용 상한 추정: ${cost_upper:.4f} (재시도 제외)")
        tokens = 0
        if pending:
            if client is None:
                with make_client(root) as sdk:
                    tokens = fill_cache(conn, pending, batch_size, sdk)
            else:
                tokens = fill_cache(conn, pending, batch_size, client)
        write_output(output_path, payload, hashes, conn)
    print(f"[완료] {output_path} ({output_path.stat().st_size / 1_000_000:.2f} MB)")
    print(f"이번 실행 API 사용량: {tokens:,} tokens | 성공 응답 기준 비용 추정: ${tokens * PRICE_PER_MILLION_TOKENS / 1_000_000:.4f}")
    print(f"캐시: {cache_path}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, default=PROJECT_ROOT / "data" / "processed" / "youth_policy.json", help="원본 정책 JSON")
    parser.add_argument("--output", type=Path, help="결과 JSON (기본: 원본과 같은 폴더의 youth_policy_embedded.json)")
    parser.add_argument("--cache", type=Path, help="SQLite 캐시 (기본: 원본과 같은 폴더의 youth_policy_embeddings.db)")
    parser.add_argument("--batch-size", type=int, default=BATCH_SIZE, help="API 요청당 최대 입력 수 (기본 64)")
    parser.add_argument("--limit", type=int, help="첫 N개만 테스트 (기본 출력 파일명에 _sample 추가)")
    parser.add_argument("--dry-run", action="store_true", help="API 호출·파일 생성 없이 입력 검사")
    args = parser.parse_args()
    input_path = args.input.resolve()
    name = "youth_policy_embedded_sample.json" if args.limit is not None else "youth_policy_embedded.json"
    output_path = (args.output or input_path.with_name(name)).resolve()
    cache_path = (args.cache or input_path.with_name("youth_policy_embeddings.db")).resolve()
    try:
        run(input_path, output_path, cache_path, batch_size=args.batch_size, limit=args.limit, dry_run=args.dry_run)
    except KeyboardInterrupt:
        print("\n중단했습니다. 저장된 배치 캐시를 이용해 재실행할 수 있습니다.", file=sys.stderr)
        return 130
    except Exception as exc:
        print(f"오류: {exc}", file=sys.stderr)
        print("성공한 배치는 캐시에 보존됩니다. 원인 해결 후 동일 명령을 재실행하세요.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
```

</details>

<a id="source-embed-load" name="source-embed-load"></a>

#### `neo4j_embed_policies.py`

저장소 경로는 `scripts/neo4j_embed_policies.py`입니다.

<details>
<summary>전체 코드 펼치기</summary>

```python
"""Attach a precomputed policy embedding file to existing YouthPolicy nodes."""

import argparse
from collections import Counter
import json
import math
from pathlib import Path
import re
import sys
import time

from neo4j_ingest import QueryAPI


MODEL = "text-embedding-3-small"
DIMENSIONS = 1536
INDEX_NAME = "youth_policy_semantic_embedding"
BATCH_SIZE = 25

WRITE = """
UNWIND $rows AS row
MATCH (p:YouthPolicy {policy_id: row.id})
CALL db.create.setNodeVectorProperty(p, 'semantic_embedding', row.vector)
SET p.embedding_model = $model, p.embedding_hash = row.hash
RETURN count(p) AS updated
"""

CREATE_INDEX = """
CREATE VECTOR INDEX youth_policy_semantic_embedding IF NOT EXISTS
FOR (p:YouthPolicy) ON (p.semantic_embedding)
OPTIONS {indexConfig: {
  `vector.dimensions`: 1536,
  `vector.similarity_function`: 'cosine'
}}
"""


def read_embeddings(path):
    source = json.loads(path.read_text(encoding="utf-8-sig"))["records"]
    rows = []
    seen = set()
    for row in source:
        policy_id = row["policy_id"]
        if not isinstance(policy_id, str) or not policy_id.strip() or policy_id in seen:
            raise ValueError("Missing or duplicate policy_id in embedding file")
        seen.add(policy_id)
        vector = row["semantic_embedding"]
        fingerprint = row["embedding_hash"]
        if row["embedding_model"] != MODEL or not re.fullmatch(r"[0-9a-f]{64}", fingerprint or ""):
            raise ValueError(f"Unexpected model or missing embedding hash for {policy_id}")
        if not isinstance(vector, list) or len(vector) != DIMENSIONS or not any(vector):
            raise ValueError(f"Invalid embedding length or zero vector for {policy_id}")
        if any(type(value) not in (int, float) or not math.isfinite(value) for value in vector):
            raise ValueError(f"Invalid vector value for {policy_id}")
        rows.append({"id": policy_id, "vector": vector, "hash": fingerprint})
    if not rows:
        raise ValueError("The embedding file contains no policy records")
    return rows


def pending_embeddings(api, rows):
    stored, _ = api.query("""
        MATCH (p:YouthPolicy)
        RETURN p.policy_id, p.embedding_model, p.embedding_hash, size(p.semantic_embedding)
    """)
    metadata = {identifier: (model, fingerprint, dimensions) for identifier, model, fingerprint, dimensions in stored}
    requested_ids = {r["id"] for r in rows}
    if len(metadata) != len(stored) or None in metadata:
        raise RuntimeError("The database contains duplicate or missing policy IDs")
    missing = requested_ids - metadata.keys()
    extra = metadata.keys() - requested_ids
    if missing or extra:
        raise RuntimeError(f"Database policy IDs differ from the file: missing={len(missing)}, extra={len(extra)}")

    pending = []
    for row in rows:
        model, fingerprint, dimensions = metadata[row["id"]]
        if dimensions is None:
            pending.append(row)
        elif (model, fingerprint, dimensions) != (MODEL, row["hash"], DIMENSIONS):
            raise RuntimeError(f"Existing embedding metadata differs for {row['id']}")
    return pending


def find_index(api):
    indexes, _ = api.query("SHOW VECTOR INDEXES YIELD name, state, labelsOrTypes, properties, options")
    candidates = [r for r in indexes if r[0] == INDEX_NAME or (r[2], r[3]) == (["YouthPolicy"], ["semantic_embedding"])]
    if len(candidates) > 1:
        raise RuntimeError("Multiple vector indexes match the intended scope")
    if not candidates:
        return None
    name, state, labels, fields, options = candidates[0]
    config = options.get("indexConfig", {})
    if ((labels, fields) != (["YouthPolicy"], ["semantic_embedding"])
            or config.get("vector.dimensions") != DIMENSIONS
            or str(config.get("vector.similarity_function")).lower() != "cosine"):
        raise RuntimeError(f"Existing vector index {name} is incompatible")
    if state == "FAILED":
        raise RuntimeError(f"Existing vector index {name} has failed")
    return name, state


def attach_embeddings(api, rows, pending, index):
    for start in range(0, len(pending), BATCH_SIZE):
        batch = pending[start:start + BATCH_SIZE]
        values, _ = api.query(WRITE, {"rows": batch, "model": MODEL})
        if values != [[len(batch)]]:
            raise RuntimeError(f"Unexpected write count in embedding batch starting at {start}")
        complete = start + len(batch)
        if complete == len(pending) or complete % (BATCH_SIZE * 10) == 0:
            print(f"embeddings written: {complete}/{len(pending)}", flush=True)

    if pending_embeddings(api, rows):
        raise RuntimeError("Some embeddings are still missing after the write")
    if index is None:
        api.query(CREATE_INDEX)
    deadline = time.monotonic() + 90
    while time.monotonic() < deadline:
        index = find_index(api)
        if index is not None and index[1] == "ONLINE":
            return index[0]
        time.sleep(2)
    raise RuntimeError("Embeddings are present but the vector index is not ONLINE yet")


def verify_search(api, rows, index_name):
    fingerprints = Counter(row["hash"] for row in rows)
    example = next((r for r in rows if fingerprints[r["hash"]] == 1), rows[0])
    neighbors, _ = api.query("""
        CALL db.index.vector.queryNodes($name, 10, $vector)
        YIELD node, score RETURN node.policy_id, score
    """, {"name": index_name, "vector": example["vector"]})
    if not any(identifier == example["id"] and score > 0.99 for identifier, score in neighbors):
        raise RuntimeError("An indexed policy was not found by its stored embedding")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True, type=Path)
    parser.add_argument("--credentials", type=Path)
    parser.add_argument("--mode", choices=("dry-run", "check", "load"), default="dry-run")
    args = parser.parse_args()
    rows = read_embeddings(args.input)
    print(f"Input: {len(rows)} policies, {MODEL}, {DIMENSIONS} dimensions", flush=True)
    if args.mode == "dry-run":
        return

    api = QueryAPI(args.credentials)
    print(f"Target: {api.target}", flush=True)
    pending = pending_embeddings(api, rows)
    index = find_index(api)
    print(f"Matched: {len(rows)}, already embedded: {len(rows) - len(pending)}, pending: {len(pending)}", flush=True)
    print(f"Index: {index if index is not None else 'absent'}", flush=True)
    if args.mode == "load":
        name = attach_embeddings(api, rows, pending, index)
        verify_search(api, rows, name)
        print(f"Verified: {len(rows)} embeddings, index {name} ONLINE, self-query matched", flush=True)


if __name__ == "__main__":
    try:
        main()
    except (KeyError, OSError, TypeError, ValueError, RuntimeError) as exc:
        sys.exit(str(exc))
```

</details>

<a id="source-verify" name="source-verify"></a>

#### `neo4j_verify_full.py`

저장소 경로는 `scripts/neo4j_verify_full.py`입니다.

<details>
<summary>전체 코드 펼치기</summary>

```python
"""Compare Neo4j with the full processed dataset using read-only queries."""

import argparse
from collections import Counter
from datetime import datetime
import json
from pathlib import Path
import runpy
import sys
import traceback


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, required=True, help="Team repository data/processed folder")
    parser.add_argument("--credentials", type=Path, required=True, help="Neo4j credentials file")
    parser.add_argument("--embedding-script", type=Path, help="Trusted embed_youth_policy.py path (defaults to the team repository's scripts folder)")
    parser.add_argument("--report", type=Path, help="Optional JSON report path")
    args = parser.parse_args()

    report = {"checked_at": datetime.now().astimezone().isoformat(), "checks": {}}
    checks = report["checks"]
    try:
        verify(args, report)
    except Exception as error:
        checks["execution"] = {"passed": False, "error": f"{type(error).__name__}: {error}"}
        traceback.print_exc()

    report["passed"] = all(
        not any(result.get(field) for field in ("missing", "extra", "duplicate", "mismatch"))
        and result.get("passed", True)
        for result in checks.values()
    )
    if args.report is not None:
        args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("passed", report["passed"], flush=True)
    return 0 if report["passed"] else 1


def verify(args, report):
    from neo4j_ingest import (
        KEYS, POLICY_EVIDENCE, PRODUCT_EVIDENCE, RATE_EVIDENCE, QueryAPI,
        graph_counts, prepare, read_rows,
    )
    from neo4j_embed_policies import DIMENSIONS, MODEL, find_index

    source = args.data_dir
    data = prepare(source, sample=False)
    api = QueryAPI(args.credentials, read_only=True)
    checks = report["checks"]
    source_rows = {
        name: read_rows(source, name)
        for name in ("deposit_products", "savings_products", "loan_products",
                     "deposit_rates", "savings_rates", "loan_rates", "youth_policy")
    }
    source_policies = {row["policy_id"]: row for row in source_rows["youth_policy"]}

    def query(cypher, **params):
        values, counters = api.query(cypher, params)
        if any(counters.get(key, 0) for key in (
            "nodesCreated", "relationshipsCreated", "propertiesSet",
            "nodesDeleted", "relationshipsDeleted", "constraintsAdded", "indexesAdded",
        )):
            raise RuntimeError("The query unexpectedly reported database changes")
        return values

    def compare(name, expected, actual_rows):
        actual = {}
        duplicates = []
        for row in actual_rows:
            key = row[0]
            if key in actual:
                duplicates.append(key)
            actual[key] = list(row[1:])
        missing = expected.keys() - actual.keys()
        extra = actual.keys() - expected.keys()
        mismatches = [key for key in expected.keys() & actual.keys() if expected[key] != actual[key]]
        checks[name] = {
            "expected": len(expected), "observed": len(actual_rows), "missing": len(missing),
            "extra": len(extra), "duplicate": len(duplicates), "mismatch": len(mismatches),
            "sample_problem_ids": list(missing)[:3] + list(extra)[:3] + duplicates[:3] + mismatches[:3],
        }
        print(name, json.dumps(checks[name], ensure_ascii=True), flush=True)

    def node_group(label, expected, relationship_projections=()):
        key = KEYS[label]
        fields = sorted({field for props, edges in expected.values() for field in props})
        projection = (
            f"MATCH (n:{label}) RETURN n.{key}, "
            "[field IN $fields | CASE WHEN field ENDS WITH '_date' "
            "THEN toString(n[field]) ELSE n[field] END]"
        )
        if relationship_projections:
            projection += ", " + ", ".join(relationship_projections)
        rows = []
        for identifier, props, *edges in query(projection, fields=fields):
            rows.append([identifier, props, *(sorted(edge) for edge in edges)])
        compare(label, {
            identifier: [[props.get(field) for field in fields], *(sorted(edge) for edge in edges)]
            for identifier, (props, edges) in expected.items()
        }, rows)

    actual_nodes, actual_edges = graph_counts(api)
    checks["counts"] = {"expected_nodes": data.nodes, "observed_nodes": actual_nodes,
                        "expected_relationships": data.relationships, "observed_relationships": actual_edges,
                        "passed": actual_nodes == data.nodes and actual_edges == data.relationships}

    constraints = query("SHOW CONSTRAINTS YIELD type, labelsOrTypes, properties RETURN type, labelsOrTypes, properties")
    unique = {
        (labels[0], fields[0]) for kind, labels, fields in constraints
        if kind in {"UNIQUENESS", "NODE_PROPERTY_UNIQUENESS"} and len(labels) == len(fields) == 1
    }
    checks["uniqueness_constraints"] = {"expected": len(KEYS), "missing": sorted(set(KEYS.items()) - unique)}
    print("Counts and uniqueness constraints read", flush=True)

    node_group("FinancialProduct", {
        p["id"]: (p["props"], (
            [p["dataset"]],
            [source_rows[f'{p["dataset"]}_products'][p["idx"]]["institution_id"]],
            [p["disclosure_id"]],
        ))
        for p in data.products
    }, (
        "[(n)-[:HAS_PRODUCT_TYPE]->(t:ProductType) | t.product_type_code]",
        "[(n)-[:OFFERED_BY]->(i:Institution) | i.institution_id]",
        "[(n)-[:HAS_DISCLOSURE]->(d:ProductDisclosure) | d.disclosure_id]",
    ))
    node_group("ProductDisclosure", {
        p["disclosure_id"]: (p["disclosure"], ([r["rate_id"] for r in p["rates"]],))
        for p in data.products
    }, ("[(n)-[:HAS_RATE_OPTION]->(r:RateOption) | r.rate_option_id]",))
    node_group("RateOption", {
        r["rate_id"]: (r["props"], ()) for p in data.products for r in p["rates"]
    })
    node_group("ProductType", {
        p["dataset"]: ({"product_type_name": p["product_type_name"]}, ()) for p in data.products
    })
    node_group("Institution", {
        i["institution_id"]: (i, ()) for i in data.institutions
    })

    def policy_relationships(policy, benefit_id):
        region_codes = sorted(set(policy.get("region_code") or []))
        operator = policy.get("operating_institution_id") or None
        return [benefit_id], region_codes, [operator] if operator is not None else []

    node_group("YouthPolicy", {
        q["id"]: (q["props"], policy_relationships(source_policies[q["id"]], q["benefit_id"]))
        for q in data.policies
    }, (
        "[(n)-[:HAS_BENEFIT]->(b:Benefit) | b.benefit_id]",
        "[(n)-[:APPLIES_TO]->(r:Region) | r.region_code]",
        "[(n)-[:OPERATED_BY]->(i:Institution) | i.institution_id]",
    ))
    node_group("Benefit", {q["benefit_id"]: (q["benefit"], ()) for q in data.policies})
    node_group("Region", {
        code: ({}, ()) for row in source_policies.values() for code in (row.get("region_code") or [])
    })

    expected = {}
    dropped = []

    def evidence(dataset, file_name, index, record_key, owner_label, owner_key, fields, values):
        for field in fields:
            original_field = {"description": "support_content",
                              "delivery_method": "policy_provision_method_code"}.get(field, field)
            original_value = source_rows[file_name][index].get(original_field)
            if values.get(field) is None:
                if original_value not in (None, "", [], {}):
                    dropped.append(f"{dataset}|{record_key}|{original_field}")
                continue
            prepared_value = json.loads(values[field]) if field == "join_method" else values[field]
            if prepared_value != original_value:
                raise ValueError(f"Prepared value differs from source at {file_name}/records/{index}/{original_field}")
            key = f"{dataset}|{record_key}|{field}|processed"
            if key in expected:
                raise ValueError(f"Duplicate expected Evidence ID: {key}")
            expected[key] = [
                dataset, f"data/processed/{file_name}.json", record_key,
                original_field, field, values[field], f"/records/{index}/{original_field}",
                [[owner_label, owner_key]],
            ]

    for p in data.products:
        kind = p["dataset"]
        props = dict(p["props"])
        if props.get("join_method") is not None:
            props["join_method"] = p["join_method_json"]
        evidence(kind, f"{kind}_products", p["idx"], p["id"], "FinancialProduct", p["id"], PRODUCT_EVIDENCE, props)
        for r in p["rates"]:
            evidence(kind, f"{kind}_rates", r["idx"], r["rate_id"], "RateOption", r["rate_id"], RATE_EVIDENCE, r["props"])
    for q in data.policies:
        evidence("youth_policy", "youth_policy", q["idx"], q["id"], "YouthPolicy", q["id"], POLICY_EVIDENCE, q["props"])
        evidence("youth_policy", "youth_policy", q["idx"], q["id"], "Benefit", q["benefit_id"],
                 ("description", "delivery_method"), q["benefit"])

    checks["dropped_source_values"] = {"count": len(dropped), "sample": dropped[:5], "passed": not dropped}
    print("dropped_source_values", json.dumps(checks["dropped_source_values"]), flush=True)
    if len(expected) != data.nodes["Evidence"]:
        raise ValueError("Expected Evidence rows differ from the ingestion count")
    actual_evidence = []
    after = ""
    while True:
        rows = query("""
            MATCH (e:Evidence)
            WHERE e.evidence_id > $after
            WITH e ORDER BY e.evidence_id LIMIT 3000
            RETURN e.evidence_id, e.source_dataset, e.source_file, e.source_record_key,
                   e.source_field, e.supports_property, e.source_value, e.source_locator,
                   [(n)-[:SUPPORTED_BY]->(e) |
                       [head(labels(n)), coalesce(n.product_id, n.rate_option_id, n.policy_id, n.benefit_id)]]
            ORDER BY e.evidence_id
        """, after=after)
        if not rows:
            break
        actual_evidence.extend(rows)
        after = rows[-1][0]
        if len(rows) < 3000:
            break
    compare("Evidence", expected, actual_evidence)

    embedding_script = args.embedding_script or source.resolve().parents[1] / "scripts" / "embed_youth_policy.py"
    policy_rows = source_rows["youth_policy"]
    previous_path = sys.path.copy()
    try:
        sys.path.insert(0, str(embedding_script.resolve().parent))
        embedding_generator = runpy.run_path(str(embedding_script))
        if (embedding_generator["MODEL"], embedding_generator["DIMENSIONS"]) != (MODEL, DIMENSIONS):
            raise ValueError("The embedding generator and importer disagree on the model or dimensions")
        hashes, _ = embedding_generator["prepare"](policy_rows)
    finally:
        sys.path[:] = previous_path
    compare("embedding_hash", {
        row["policy_id"]: [digest] for row, digest in zip(policy_rows, hashes, strict=True)
    }, query("MATCH (p:YouthPolicy) RETURN p.policy_id, p.embedding_hash"))

    vector_coverage = query("""
        MATCH (p:YouthPolicy)
        RETURN count(p), count(p.semantic_embedding), sum(CASE
            WHEN size(p.semantic_embedding) = $dimensions AND p.embedding_model = $model
                 AND p.embedding_hash IS NOT NULL THEN 1 ELSE 0 END),
            sum(CASE WHEN any(x IN p.semantic_embedding WHERE x <> 0) THEN 1 ELSE 0 END)
    """, dimensions=DIMENSIONS, model=MODEL)[0]
    index = find_index(api)
    checks["policy_embeddings"] = {
        "policies": vector_coverage[0], "with_embedding": vector_coverage[1],
        "with_expected_dimensions_and_metadata": vector_coverage[2],
        "with_nonzero_embedding": vector_coverage[3],
        "expected_dimensions": DIMENSIONS, "index": index,
        "passed": vector_coverage == [len(data.policies)] * 4 and index is not None and index[1] == "ONLINE",
    }
    report["source_coverage_notes"] = {
        "products_by_type": dict(Counter(p["dataset"] for p in data.products)),
        "products_without_rate_options_by_type": dict(Counter(p["dataset"] for p in data.products if not p["rates"])),
        "policies_without_region_codes": sum(not row.get("region_code") for row in policy_rows),
        "policies_without_operator_code": sum(not row.get("operating_institution_id") for row in policy_rows),
        "institution_codes_with_conflicting_source_names": len(data.name_conflicts),
        "loan_options_without_average_rate": sum(
            r["props"].get("average_rate") is None
            for p in data.products if p["dataset"] == "loan" for r in p["rates"]
        ),
    }
    print("policy_embeddings", json.dumps(checks["policy_embeddings"]), flush=True)
    print("source_coverage_notes", json.dumps(report["source_coverage_notes"]), flush=True)


if __name__ == "__main__":
    raise SystemExit(main())
```

</details>

<a id="source-data" name="source-data"></a>

### 정제 데이터 파일 목록

기준 커밋의 각 파일에서 `records` 배열의 길이를 확인했습니다.

| 파일 | 레코드 수 |
| --- | ---: |
| `data/processed/deposit_products.json` | 434 |
| `data/processed/deposit_rates.json` | 2,808 |
| `data/processed/savings_products.json` | 338 |
| `data/processed/savings_rates.json` | 1,539 |
| `data/processed/loan_products.json` | 58 |
| `data/processed/loan_rates.json` | 106 |
| `data/processed/youth_policy.json` | 4,018 |

<a id="source-deposit-rate" name="source-deposit-rate"></a>

### 정제 예금 금리 레코드

`data/processed/deposit_rates.json`의 `/records/3`에 있는 WON플러스예금 12개월 단리 레코드입니다. `base_rate` 값이 3.60%의 근거입니다.

```json
{
  "disclosure_month": "202610",
  "institution_id": "0010001",
  "product_code": "WR0001B",
  "rate_type_code": "S",
  "rate_type": "단리",
  "term_months": 12,
  "base_rate": 3.6,
  "max_rate": 3.6,
  "disclosure_end_date": null,
  "disclosure_end_date_status": "not_provided",
  "max_limit": null,
  "max_limit_status": "unknown",
  "product_id": "fss:deposit:0010001:WR0001B",
  "rate_basis": {
    "base_rate": "advertised_base_rate",
    "max_rate": "advertised_max_rate"
  }
}
```

<a id="source-validation-report" name="source-validation-report"></a>

### 검증 결과 JSON

2026년 11월 30일 팀 AuraDB 전수 대조 결과입니다. 저장소 경로는 `docs/neo4j/validation-2026-11-30.json`입니다.

<details open>
<summary>전수 검증 결과 JSON</summary>

```json
{
  "checked_at": "2026-11-30T10:48:53.021920+09:00",
  "checks": {
    "counts": {
      "expected_nodes": {
        "FinancialProduct": 830,
        "ProductDisclosure": 830,
        "RateOption": 4453,
        "ProductType": 3,
        "Institution": 596,
        "YouthPolicy": 4018,
        "Benefit": 4018,
        "Region": 262,
        "Evidence": 37922
      },
      "observed_nodes": {
        "Institution": 596,
        "FinancialProduct": 830,
        "ProductType": 3,
        "ProductDisclosure": 830,
        "Evidence": 37922,
        "RateOption": 4453,
        "YouthPolicy": 4018,
        "Region": 262,
        "Benefit": 4018
      },
      "expected_relationships": {
        "SUPPORTED_BY": 37922,
        "APPLIES_TO": 211813,
        "OPERATED_BY": 1516,
        "HAS_DISCLOSURE": 830,
        "HAS_PRODUCT_TYPE": 830,
        "OFFERED_BY": 830,
        "HAS_RATE_OPTION": 4453,
        "HAS_BENEFIT": 4018
      },
      "observed_relationships": {
        "OFFERED_BY": 830,
        "HAS_PRODUCT_TYPE": 830,
        "HAS_DISCLOSURE": 830,
        "SUPPORTED_BY": 37922,
        "HAS_RATE_OPTION": 4453,
        "OPERATED_BY": 1516,
        "APPLIES_TO": 211813,
        "HAS_BENEFIT": 4018
      },
      "passed": true
    },
    "uniqueness_constraints": {
      "expected": 9,
      "missing": []
    },
    "FinancialProduct": {
      "expected": 830,
      "observed": 830,
      "missing": 0,
      "extra": 0,
      "duplicate": 0,
      "mismatch": 0,
      "sample_problem_ids": []
    },
    "ProductDisclosure": {
      "expected": 830,
      "observed": 830,
      "missing": 0,
      "extra": 0,
      "duplicate": 0,
      "mismatch": 0,
      "sample_problem_ids": []
    },
    "RateOption": {
      "expected": 4453,
      "observed": 4453,
      "missing": 0,
      "extra": 0,
      "duplicate": 0,
      "mismatch": 0,
      "sample_problem_ids": []
    },
    "ProductType": {
      "expected": 3,
      "observed": 3,
      "missing": 0,
      "extra": 0,
      "duplicate": 0,
      "mismatch": 0,
      "sample_problem_ids": []
    },
    "Institution": {
      "expected": 596,
      "observed": 596,
      "missing": 0,
      "extra": 0,
      "duplicate": 0,
      "mismatch": 0,
      "sample_problem_ids": []
    },
    "YouthPolicy": {
      "expected": 4018,
      "observed": 4018,
      "missing": 0,
      "extra": 0,
      "duplicate": 0,
      "mismatch": 0,
      "sample_problem_ids": []
    },
    "Benefit": {
      "expected": 4018,
      "observed": 4018,
      "missing": 0,
      "extra": 0,
      "duplicate": 0,
      "mismatch": 0,
      "sample_problem_ids": []
    },
    "Region": {
      "expected": 262,
      "observed": 262,
      "missing": 0,
      "extra": 0,
      "duplicate": 0,
      "mismatch": 0,
      "sample_problem_ids": []
    },
    "dropped_source_values": {
      "count": 0,
      "sample": [],
      "passed": true
    },
    "Evidence": {
      "expected": 37922,
      "observed": 37922,
      "missing": 0,
      "extra": 0,
      "duplicate": 0,
      "mismatch": 0,
      "sample_problem_ids": []
    },
    "embedding_hash": {
      "expected": 4018,
      "observed": 4018,
      "missing": 0,
      "extra": 0,
      "duplicate": 0,
      "mismatch": 0,
      "sample_problem_ids": []
    },
    "policy_embeddings": {
      "policies": 4018,
      "with_embedding": 4018,
      "with_expected_dimensions_and_metadata": 4018,
      "with_nonzero_embedding": 4018,
      "expected_dimensions": 1536,
      "index": [
        "youth_policy_semantic_embedding",
        "ONLINE"
      ],
      "passed": true
    }
  },
  "source_coverage_notes": {
    "products_by_type": {
      "deposit": 434,
      "savings": 338,
      "loan": 58
    },
    "products_without_rate_options_by_type": {
      "loan": 1
    },
    "policies_without_region_codes": 0,
    "policies_without_operator_code": 2502,
    "institution_codes_with_conflicting_source_names": 24,
    "loan_options_without_average_rate": 52
  },
  "passed": true
}
```

</details>
