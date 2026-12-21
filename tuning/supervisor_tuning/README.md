# Supervisor Primary Tuning (RunPod)

순수 `supervisor_primary` 선택 모델만 비교·튜닝하는 독립 프로젝트입니다. 기존 서비스, 에이전트, 골든셋, CI/CD 및 백엔드 환경을 변경하지 않습니다.

## 1. 설치 위치 및 Git 관리

기존 프로젝트 루트에 ZIP을 풀면 `tuning/` 공용 환경과 `tuning/supervisor_tuning/` 하위 프로젝트가 생성됩니다. 공용 환경 설치, Git 제외 규칙 및 이전 버전에서의 이전 절차는 [상위 README](../README.md)를 참고하십시오.

```text
tuning/
  .env.example
  .env                       # 로컬/RunPod에서 생성, Git 제외
  setup.sh                   # 모든 하위 튜닝 프로젝트에서 공유
  requirements.txt
  .venv/                     # 설치 시 생성
  hf_cache/                  # 기본 공용 모델 캐시
  supervisor_tuning/
    00_environment.ipynb
    01_model_benchmark.ipynb
    02_model_selection.ipynb
    03_training_experiment.ipynb
    04_final_training.ipynb
    05_final_test.ipynb
    06_result_analysis.ipynb
    configs/
    data/
    workflow.py
    local_model.py
    primary_data.py
    openai_baseline.py
    ...
```

## 2. RunPod 실행

저장소에서 `git sparse-checkout set tuning`으로 가져온 후 `tuning/`에서 `bash setup.sh`를 실행합니다. 이미 공용 환경이 있으면 하위 프로젝트별 추가 설치는 필요하지 않습니다. `tuning/.env`에 OpenAI API 키를 입력하고 JupyterLab에서 `supervisor_tuning/00_environment.ipynb`를 열어 **MLE Tuning (shared .venv)** 커널을 선택합니다.

학습 결과는 `supervisor_tuning/runs/<run_name>/`에 별도로 저장합니다. 공용 환경이나 캐시를 이동하더라도 기존 실험 파일을 자동 삭제하지 않습니다.

A40 48GB 한 장을 우선 권장합니다. 8B BF16 가중치만 약 16GB이며 activation 등 추가 메모리가 필요합니다. 24GB는 4B 중심이나 QLoRA에 적합하지만 현재 BF16 8B 비교 및 pilot까지 실행하기에는 여유가 적습니다. 실제 GPU 환경에서 스모크 테스트를 먼저 수행하십시오. 공용 Python 및 CUDA 설치 조건은 상위 README에 있습니다.

## 3. 순수 선택 계약

질문과 제한된 최근/활성 상담 문맥 및 실제 선택 카탈로그를 입력으로 사용하고, 정답은 `route`와 `selections`만 포함합니다.

```json
{"route":"template","selections":[{"template_id":"contract_switch"}]}
```

등록 ID 54개 중 `custom` 제외 53개, 전략 15개, Route 5개. 최대 4개 ID, 전략 최대 1개, 비-template Route는 빈 selections. 분기별 지시문/조건 추출/프로필/실행 계획/금융 답변은 학습하지 않습니다.

데이터/카탈로그 생성 기준: main `7a56912243c039f770cc8e21b9cd379d1e9ec7a8`. 2026-12-21 확인한 main `36c2a0848a52fc0db5740f8861e6dc0096f1e941`에서 `structured_decision.py`, `template_input_catalog.py` blob 동일. 두 커밋 간 비교에서 task/scenario registry와 기존 Supervisor 골든셋 변경도 목록에 없었습니다. 데이터의 원래 출처 및 해시를 보존합니다.

## 4. 데이터

| 파일 | 건수 | 용도 |
|---|---:|---|
| train.json | 2990 | pilot subset / 전체 SFT |
| dev.json | 381 | 후보 모델·학습 방식 선택 |
| test.json | 277 | 최종 결정 후 독립 시험 |

합계 3648건. 이전 패키지의 JSON과 카탈로그는 byte-for-byte 보존했습니다. 합성 질문 데이터로 독립 전문가 전수 검수는 하지 않았습니다. 정규화 정확 일치/패턴 그룹 중복 검증을 수행하며 공식 골든셋 71문항 원본/정답은 학습에 포함하지 않습니다(보호 지문만 보유). 의미적 중복 없음의 완전한 보장은 아닙니다. `build_dataset.py` 및 질문 원본을 통해 데이터 재생성이 가능하며, 의도적 수정은 데이터 manifest 갱신과 별도 검토가 필요합니다.

## 5. 실험 순서

| Notebook | 역할 |
|---|---|
| 00 | 데이터 및 환경 검증, 실험 프로필·실제 API 모델 설정 |
| 01 | 동일 dev에서 OpenAI 및 로컬 3종 baseline 비교 |
| 02 | Exact Match, Macro F1, 유효성, 지연 기준 top 2 확정 |
| 03 | top 2의 BF16 LoRA16 pilot → winner의 LoRA32/QLoRA16 비교 → 최종 선택 동결 |
| 04 | 선정 원본 모델에서 전체 2990건으로 새 adapter 학습 |
| 05 | 동결 후 독립 test 277건 (OpenAI/Base/Tuned; QLoRA이면 NF4 Base 추가) |
| 06 | 결과표, 그래프, 템플릿별 F1, 오답/회귀, 토큰·시간·VRAM, adapter export |

모든 유료 단계는 기본 비활성화 상태입니다. 00에서 `APPLY_CONFIG=True`로 설정을 저장하고, 다음 노트북에서 해당 `RUN_*` 또는 `CONFIRM_*`를 True로 바꿔 실행합니다. API 모델 ID는 `configs/run.json`에 저장하고 비밀 키는 오직 상위 `tuning/.env`에서 읽습니다(파일에 없으면 프로세스 환경변수 fallback). 다른 .env 항목은 불러오지 않습니다. 운영 Decision 모델 ID는 `SUPERVISOR_DECISION_MODEL` → `OPENAI_MODEL` → `SUPERVISOR_PLANNING_MODEL` 순으로 해석됩니다. 실제 유효 모델 ID를 00의 `OPENAI_MODEL`에 입력하고, 운영에서 `SUPERVISOR_DECISION_REASONING_EFFORT`를 설정한 경우 `OPENAI_REASONING_EFFORT`도 동일하게 지정합니다. 미설정이면 None을 유지합니다. API 타임아웃 등 실행환경은 운영과 다를 수 있습니다.

- 스모크: `PROFILE='smoke'`, `RUN_NAME='smoke_01'`, dev 12건, pilot train 32건, 2 steps. 04~05는 실행 불가. 기능 검증용이며 모델 선정 성능으로 보고하지 않습니다.
- 정식: `PROFILE='full'`, `RUN_NAME='full_01'`, dev 381건, pilot train 600건/1 epoch, 최종 train 2990건/3 epochs. 기존 `.env`는 재사용합니다. 모든 실행은 결과를 run 폴더에 저장하고 동일 설정의 완료된 단계를 재사용합니다. API는 완료 행 단위 journal, 학습은 checkpoint를 명시적으로 resume 가능. 로컬 평가는 완료한 모델 단위 저장이며 중간 실패 시 해당 모델 평가를 다시 실행합니다. 변경 설정으로 기존 run을 덮어쓰지 않습니다.

## 6. 모델·학습 방법

| 키 | 모델 | 특징 |
|---|---|---|
| qwen4 | Qwen/Qwen3-4B-Instruct-2507 | 기존 추천, 4B 비추론 |
| qwen8 | Qwen/Qwen3-8B | 더 큰 모델, 비추론 모드 |
| gemma4 | google/gemma-3-4b-it | 다른 아키텍처, 텍스트 입력만 사용 |

모델은 원래 instruction-tuned 모델이며 파인튜닝 전 baseline입니다. 모델 ID/실험 대상은 `configs/models.json`에서 변경 가능하며 등록된 지원 family 안에서 사용합니다. Qwen3.5-4B는 현 고정 Transformers 4.56.2 환경과의 호환성을 검증하지 못해 기본 후보에서 제외했습니다. 모델 라이선스 검토가 필요한 `gemma4`는 실제 약관을 확인한 뒤 00의 `LICENSE_REVIEWED`에 추가하십시오. Gemma의 gated 다운로드에는 HF 계정의 약관 동의 및 `hf auth login`이 필요할 수 있습니다. 공용 캐시와 동일한 HF_HOME으로 인증하는 명령은 상위 README를 참고하십시오. HF 자격증명을 `.env`에 추가할 필요는 없습니다. 인증/사용 조건을 충족하지 못하는 모델은 시작 전에 후보에서 제거하고 실험에서 제외 이유를 기록합니다.

공통 SFT: completion-only loss, LoRA rank 16/alpha 32, rank 32/alpha 64 또는 4-bit NF4 QLoRA rank 16/alpha 32, BF16, 1e-4, batch 1, grad accumulation 8, 최대 8192 tokens, gradient checkpointing. 실제 길이가 초과되면 잘라내지 않고 중단합니다. 모델의 실제 HF revision을 고정하여 기록합니다. 최종 방법 선정은 dev 기준입니다. 48GB로 모든 모델 및 학습 조합이 실행된다는 보장은 없으며 스모크로 확인합니다.

## 7. 공정 비교 및 결과

OpenAI 자유 출력과 로컬은 동일한 명시적 JSON Schema 안내 프롬프트를 사용하고, 운영 OpenAI strict는 원래 프롬프트와 schema 강제 출력으로 별도 기록합니다. API와 로컬의 토큰 상한/내부 reasoning/인프라 및 chat format은 동일하지 않을 수 있습니다. 로컬은 greedy, 비추론, 192 generated tokens; API 기본 max_output_tokens=2400. 정확한 판정기는 공통이며 원본 출력에 credit을 부여합니다. 잘못된 JSON/ID를 사후 수정하거나 서버 pruning으로 보완하지 않습니다. 순서는 의미에 영향 없는 것으로 판정합니다. 추론 시간은 로컬 warm generation/decode, API round trip으로 정의가 다릅니다.

주요 결과: Exact Match, Route, Template Micro/Macro F1, Scenario positive exact/false positives, 복합/후속 상담 정확도, JSON/contract valid rate, latency, GPU peak allocated/reserved, 학습 시간, API 토큰. API 가격은 자동 산출하지 않습니다. GPU 비용 추정은 실제 시간당 요금을 선택적으로 입력했을 때 각 측정 stage에 대해 계산하며 전체 청구액은 아닙니다. `runs/<run_name>/`의 JSON/CSV/adapter를 확인하십시오.

운영에 연결하려면 `supervisor_primary`만 로컬 모델로 라우팅하고 `supervisor_extraction`은 기존 OpenAI를 유지하는 별도 패치와 공식 골든셋 및 E2E 회귀 검증이 필요합니다. 이 패키지에 운영 코드 변경은 없습니다.
