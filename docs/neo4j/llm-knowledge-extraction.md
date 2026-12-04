# LLM 지식 추출 및 S-P-O 트리플 생성

금융상품·청년정책 청크를 OpenAI에 전달해 주어·관계·목적어와 근거 구절을 추출합니다. 출력에는 원문 청크와 정제 데이터의 레코드를 다시 찾을 수 있는 식별자, 인용문, 청크 내 문자 위치가 포함됩니다.

## 실행

저장소 루트에서 PowerShell로 실행합니다. [루트 실행 가이드](../../README.md)에 따라 백엔드 의존성을 설치하고, `backend/.env` 또는 현재 환경에 `OPENAI_API_KEY`와 `OPENAI_MODEL`을 설정합니다. 기존 금융 평가 환경의 `FINANCE_LLM_API_KEY`와 `FINANCE_LLM_MODEL`도 사용할 수 있습니다. 지정하는 모델은 Chat Completions의 JSON 모드를 지원해야 합니다.

```powershell
$knowledgeChunks = Join-Path $env:TEMP 'yfin-knowledge-chunks'
uv run --project backend --locked python -X utf8 scripts/build_finance_chunks.py --output-dir $knowledgeChunks
uv run --project backend --locked python -X utf8 scripts/extract_knowledge_triples.py --chunks (Join-Path $knowledgeChunks 'chunks.jsonl') --chunk-type policy_benefit --limit 3 --output (Join-Path $knowledgeChunks 'knowledge_triples.json')
```

다른 관계를 추출하려면 `--chunk-type`에 아래 청크 유형을 지정합니다. 여러 유형을 선택할 때는 옵션을 반복합니다. `--limit`은 필터를 적용한 뒤 입력 순서대로 선택할 청크 수이며, 기본은 10개입니다. 선택된 청크의 본문은 설정된 OpenAI API로 전송되며 호출 비용이 발생할 수 있습니다.

| 청크 유형 | 지원 관계 |
| --- | --- |
| `product_overview` | `OFFERED_BY`, `HAS_PRODUCT_TYPE` |
| `rate_option` | `HAS_DISCLOSURE`, `HAS_RATE_OPTION` |
| `policy_eligibility` | `APPLIES_TO` |
| `policy_benefit` | `HAS_BENEFIT` |

## 결과 확인

- `triples`에는 기존 카탈로그 식별자를 사용하는 주어·관계·목적어와 `evidence`가 들어 있습니다. 같은 트리플의 서로 다른 근거는 한 레코드에 모입니다.
- `evidence`의 `source_file`, `source_path`, `source_record_id`는 청크 매니페스트의 출처 정보입니다. `chunk_start`와 `chunk_end`는 청크 본문 기준의 0부터 시작하는 문자 위치이며 끝 위치는 포함하지 않습니다.
- 온톨로지 관계 방향, 대상 ID, 청크에 있는 그대로의 인용문과 목적어 표기를 검사합니다. 제외 사유는 `rejections`에 기록되고, 제외 건이 있으면 상태는 `partial`입니다. 결과는 의미 검토가 필요한 후보이므로 `review_status`가 `unreviewed`로 기록됩니다.
- `usage`에는 LLM 호출 수, 재시도 수, 토큰 사용량이 들어 있습니다. 실행이 끝나면 결과 JSON이 교체됩니다. 호출 오류나 잘못된 응답 형식으로 실행이 중단되면 오류를 출력하고 기존 결과 파일을 보존합니다.
