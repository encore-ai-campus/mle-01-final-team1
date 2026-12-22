# Supervisor Primary — 선택 전용 튜닝

## 시작하기

[공용 환경 설치](../README.md) 후 아래 명령으로 설정한다. 신규 모델 전체 다운로드나 유료 생성은 실행하지 않는다.

```bash
cd /workspace/mle-01-final-team1/tuning/supervisor_tuning
../.venv/bin/python 00_environment/prepare_run.py --configure --profile smoke --gpu --hf-check --api-check
```

OpenAI 401이면 `--refresh-api-key`를 추가한다. `configs/run.json`의 명시적 모델 ID가 우선하고 비어 있으면 공용 `.env` / 환경변수를 사용한다. 모델 ID와 reasoning effort는 실제 운영 Decision 설정에 맞춘다. 메타데이터 접근이 성공해도 실제 Responses 생성은 별도로 검증해야 한다.

JupyterLab에서 **MLE Tuning (shared .venv)** 커널을 선택하고 00부터 순서대로 실행한다. 모든 `RUN_*`, `CONFIRM_*`, `EXPORT` 스위치는 기본 False다. 미리보기와 보고서 생성은 비용이 드는 실험을 시작하지 않는다. 필요한 셀만 True로 바꾼다. 커널이나 설정을 바꿀 때는 관련 커널을 종료/재시작한다.

## 폴더 구성과 실행 순서

| 폴더 / Notebook | 목적 / 완료 조건 |
|---|---|
| [00_environment](00_environment/00_environment.ipynb) | 환경·설정·데이터 검수, GPU/NF4/tokenizer preflight |
| [01_model_benchmark](01_model_benchmark/01_model_benchmark.ipynb) | 운영 OpenAI 및 로컬 BF16 비교, `shortlist.json` 확정 |
| [02_training_experiment](02_training_experiment/02_training_experiment.ipynb) | 공통 LoRA16 pilot, 모델 및 학습 방법 비교·`final_choice.json` 확정 |
| [03_final_training](03_final_training/03_final_training.ipynb) | 확정 모델 전체 학습·dev 평가, `final/adapter` 생성 |
| [04_final_test](04_final_test/04_final_test.ipynb) | 합성 독립 시험 및 공식 Primary 골든셋 별도 평가 |
| [05_result_analysis](05_result_analysis/05_result_analysis.ipynb) | 결과·오류 분석, 선택적 새 질문 검증 및 `adapter_export.zip` |

01에서 비교와 후보 확정을 함께 한다. 02의 예비 학습/방법 비교는 후보와 데이터가 같으므로 한 문서에 두었다. 03/04/05는 학습, 독립 평가, 결과 확인의 비용 및 책임이 서로 달라 분리한다.

- `engine/`: 여러 단계에서 재사용하는 실행 제어, 모델 입출력/학습, 정답 계약/평가, API, 보고서, 설정 및 복구 코드. 단계별 복제하지 않는다.
- `configs/`, `data/`: 실험 설정과 실제 학습/평가 입력. [데이터 계약](data/README.md) 참고.
- `dataset_tools/`: 카탈로그 추출 및 데이터 생성 원본/도구. 일반 튜닝에서는 실행하지 않는다.
- `tests/`: CPU 모의 회귀 테스트 및 테스트 전용 의존성. `docs/`: 검증 이력. `runs/`: 로컬 실행 산출물.

## 실험 범위 및 데이터

학습·튜닝 모델 추론에는 템플릿 설명이나 전체 ID 목록이 없다. 질문, 최근 대화 및 필요한 활성 상담 문맥과 짧은 JSON 출력 안내만 전달한다. 54개 등록 중 53개 선택 ID(`custom` 제외), 15개 전략, 5개 Route를 대상으로 최대 4개 서로 다른 ID·최대 1개 전략을 선택한다. 분기/필드 추출/금융 답변/실행 명령은 학습하지 않는다.

```json
{"route":"template","selections":[{"template_id":"contract_switch"}]}
```

| 분할 | 원본 + 보강 | 합계 |
|---|---:|---:|
| train | 2990 + 41 | 3031 |
| dev | 381 + 17 | 398 |
| test | 277 + 21 | 298 |
| 전체 | 3648 + 79 | 3727 |
| 공식 Primary oracle | 독립 최종 시험 | 71 |

79건은 동일 분할 원본 조합과 recent-only 후속 질문을 추가한 합성 데이터다. 전체 ID·Route·선택 수 0~4개를 검증한다. 원본 및 보강 데이터 해시, 그룹·정규화 질문·공식 지문 분리를 검사하지만 의미상 유사 사례까지 없음을 보장하지 않는다. 공식 oracle은 `review_required`, 허용 Route와 선택 집합을 보존하고 `@branch`만 제거한다. 기억/프로필 후처리 및 전체 E2E는 평가하지 않는다. 현재 운영 최초 선택에 직접 전달되지 않는 `reference_context`를 새로 주입하지 않는다.

## 비교 및 학습 방법

| 후보 | 모델 |
|---|---|
| qwen4 | Qwen/Qwen3-4B-Instruct-2507 |
| qwen8 | Qwen/Qwen3-8B (non-thinking) |

노트북과 prepare_run.py는 configs/active_models.json에 등록된 후보만 실행한다. configs/models.json은 기존 실험과의 호환성을 위해 전체 모델 정의를 보존한다.

공통 LoRA16(BF16, alpha 32)으로 상위 후보의 적응력을 평가한 뒤 선정 모델에서 LoRA32(BF16, alpha 64)와 QLoRA16(NF4, alpha 32)을 비교한다. completion-only loss, learning rate 1e-4, batch 1, grad accumulation 8, max 8192 tokens, gradient checkpointing. 토큰이 초과되면 잘라내지 않고 중단한다. 실제 모델 revision을 고정하고 최종 전체 학습은 원본 모델에서 새 Adapter로 시작한다. 50 optimizer step마다 및 마지막 step에 체크포인트를 저장한다.

초기 비교는 카탈로그 포함 OpenAI free/production strict 및 local BF16이다. 후보 선정은 dev 완전 일치 → 지원 ID macro F1 → 유효율 → 낮은 지연시간 순서다. 최종 독립 시험은 동일 정밀도/질문/설명 없는 입력에서 Base와 Tuned를 비교하며 카탈로그 포함 Base/OpenAI는 별도의 운영 기준선으로 보존한다. 잘못된 출력을 보정하지 않는다. API 왕복 시간과 로컬 warm inference 지연은 범위가 다르다.

**Smoke:** 12 dev, 32 pilot train, 2 optimizer step. 00~02로 동작을 검증한다. 정식 점수로 사용하지 않는다. **Full:** 398 dev, 600 pilot train, 3031 final train, 3 epoch. smoke 이후 새 이름으로 00부터 반복한다.

```bash
../.venv/bin/python 00_environment/prepare_run.py --configure --profile full --run-name full_layout_01 --gpu --hf-check
```

기본 strict 추가 평가 시 full의 OpenAI 요청 수는 398×2 + 298×2 + 71 = 1,463건(재시도/smoke 제외). 유료 생성은 01 및 04에서 명시적으로 실행하며 실제 비용은 토큰 및 모델 단가에 따른다.

## 결과, 재개, 내보내기

- `runs/<run_name>/reports/<단계>.md/.json` 및 CSV: 각 노트북 마지막 셀에서 저장된 측정값만 보고한다. 05에서 53개 ID별 F1/support, Route·선택 수·문맥별 결과, 오답·회귀·토큰을 확인한다. 지지 건수 0인 ID는 성능 근거가 아니다. 비용은 측정 시간 기준 추정치이며 청구액이 아니다.
- 완료된 평가 row는 재개하고, `RESUME=True`는 호환되는 완전한 체크포인트에만 적용한다. API revision 불일치, 잘못된 커널, 실행 잠금, 설정/코드/데이터 불일치는 중단한다. 실패한 후보는 기록 후 명시적으로 제외한다. 이전 실행 결과를 삭제하거나 덮어쓰지 않는다.
- 05에서 `EXPORT=True`로 시험된 Adapter, 모델 revision, 정밀도, 추론 프롬프트/계약, 서버용 검증 카탈로그와 보고서를 저장한다. 비밀값·전체 가중치·캐시·체크포인트는 제외한다. 추론 helper는 ZIP의 `inference/engine/`에 있다. 실제 운영 연동은 최초 `supervisor_primary`만 교체하고 추출·다른 에이전트는 유지해야 한다.

## 유지보수 및 검증

```bash
# Linux, project root (supervisor_tuning)
../.venv/bin/python -m unittest discover -q
# Data tools: intentionally regenerate only in a reviewed copy, never during training.
python dataset_tools/build_composition_extension.py
```

Windows에서는 저장소 루트에서 `uv run --no-project --with-requirements tuning/supervisor_tuning/tests/requirements.txt python -X utf8 -m unittest discover -s tuning/supervisor_tuning -t tuning/supervisor_tuning -q`를 사용한다. GPU 의존성이나 키 없이 모의 검증한다. 구조 변경 이후 이전 실행의 frozen code hash가 다르면 `prepare_run.py --configure --run-name ...`으로 새 이름을 사용한다. 이전 보고서/Adapter는 유지한다. [검증 이력](docs/VERIFICATION.md) 참고.
