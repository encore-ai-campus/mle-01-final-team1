# 전처리 및 LLM 지식 추출 결과 샘플

GraphRAG 청크 및 Neo4j 연결 시험 데이터는 [`chunk_sample/`](chunk_sample/)과 [`neo4j_aligned_sample/`](neo4j_aligned_sample/)에 있다. 평가 문제와 검수표는 [`../evaluation/`](../evaluation/)에 둔다.

금융상품·청년정책 정제 데이터에서 대표 레코드 3건을 골랐습니다. 같은 레코드로 만든 공개 카탈로그 청크 3건을 팀 OpenAI API에 전달해 S-P-O 추출을 실행했습니다. 실행 코드는 [LLM 지식 추출 가이드](../../docs/neo4j/llm-knowledge-extraction.md)에 있습니다.

| 파일 | 내용 |
| --- | --- |
| [전처리 JSON](preprocessed-sample.json) | 정제 레코드 전체와 원본 파일·JSON 위치 |
| [전처리 CSV](preprocessed-sample.csv) | 동일한 3건의 식별자, 출처와 비교용 주요 필드 |
| [LLM 추출 JSON](knowledge-extraction-sample.json) | 입력 청크, 실행 정보, 채택 트리플 2건과 제외 사유 3건 |
| [LLM 추출 CSV](knowledge-extraction-sample.csv) | 채택 트리플과 원문 근거를 증빙 1건당 1행으로 정리 |

## 입력과 출력

| 입력 레코드 | 정제 데이터 위치 | LLM 추출 결과 |
| --- | --- | --- |
| 우리은행 WON플러스예금 상품 | [deposit_products.json](../processed/deposit_products.json) `/records/0` | `OFFERED_BY` 1건 채택, 제안 1건 제외 |
| WON플러스예금 12개월 단리 금리 | [deposit_rates.json](../processed/deposit_rates.json) `/records/3` | 제안 2건 제외 |
| 가족돌봄청(소)년 자기돌봄비 지원 정책 | [youth_policy.json](../processed/youth_policy.json) `/records/0` | `HAS_BENEFIT` 1건 채택 |

LLM 실행은 **`partial`**로 기록됐습니다. 제외된 제안의 사유는 모두 `object_mention_mismatch`입니다. 채택된 트리플의 근거 인용은 저장된 청크 텍스트와 문자 위치가 일치하며, `review_status`는 추출기의 상태인 `unreviewed`로 보존했습니다.

CSV는 UTF-8 BOM으로 저장했습니다. 식별자를 담은 `record_key`, `subject`, `object`는 레이블을 앞에 붙인 문자열입니다. LLM 결과 JSON에서 모델, 호출 수, 토큰 사용량을 확인할 수 있습니다.
