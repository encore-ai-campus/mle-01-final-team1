# 검증 기록 — shared tuning / multi-model workflow

2026-12-21 확인한 main: `36c2a0848a52fc0db5740f8861e6dc0096f1e941`.
기존 데이터의 출처 main: `7a56912243c039f770cc8e21b9cd379d1e9ec7a8` (`strict_v7_6_stability`).
두 커밋의 `structured_decision.py` blob `389a5685a63eb3356a7993ca65d6fbd9de0f2026`, `template_input_catalog.py` blob `1595163c60d500cef38b8f2a693630f8bfdd1a46` 동일 확인. 커밋 비교의 변경 파일 목록에서 task/scenario registry 및 Supervisor gold set 변경 없음 확인. GitHub 쓰기 작업 없음.

## 재사용 데이터
- 이전 ZIP의 data/ 내용 동일; train 2990 / dev 381 / test 277, 합계 3648, 원본 패턴 934개.
- 53 ID, 15 전략, 5 Route; manifest SHA256 및 routing schema 검사.
- 정규화 정확 중복, 패턴 그룹 교차분할, 공식 골든셋 71 지문 중복 검사 통과.
- 합성 데이터의 전수 전문가 검수 또는 의미 중복 없음은 보장하지 않음. 원본 데이터와 이전 검증 결과를 유지함.

## 이전 main 호환 패키지 검증 (이력)
- `python -m unittest test_primary test_workflow -q`: 22개 통과.
  - 기존 데이터/선택/평가/API 모의응답 13개.
  - `.env` 지정 위치, root 비밀 무시, fallback, 미설정 API/라이선스 검증, preview 비변경, 설정 동결 및 스모크/최종 시험 차단, 모의 shortlist/pilot/method 선택, 모델별 chat template 및 completion masking 및 후보/Reasoning 설정 검사 9개.
- 7개 nbformat 검증 및 23개 코드 셀 컴파일 통과.
- 00_environment 노트북의 전체 CPU 검수 셀 실행 통과; 실제 데이터 분포 출력, run 폴더 미생성 확인.
- `bash -n setup.sh` 통과.

## 이전 패키지의 미검증 및 결정 사항 (이력)
- 실제 CUDA wheel 설치, HF 모델 다운로드/접근, 각 모델 tokenizer와 GPU 실행, BF16 LoRA/QLoRA, 실제 유료 OpenAI API 호출 미수행. GPU 및 모델 라이선스/접근/호환성 스모크가 필요함.
- 실제 최종 모델 선정과 학습 성능은 아직 측정하지 않음. 48GB 환경은 권장안, 모든 모델 설정 실행 보장은 아님.
- 사용자 요청으로 EXAONE 제거. 비교군은 OpenAI API, Qwen3 4B/8B, Gemma 3 4B. Qwen3.5-4B는 기존 호환성 제한으로 제외. Gemma는 텍스트 전용 사용 경로 구현, 실제 체크포인트 미실행.
- 별도 `.venv`와 설치 파일 제공, 전이 의존성 전체 lock 또는 가상환경 바이너리 포함하지 않음. `.env`는 setup.sh가 없을 때 생성하며 기존 키를 덮어쓰지 않음.
- 기존 운영 backend import 없이 실행하도록 구성. 실제 Supervisor 연결과 공식 gold/E2E 평가 미수행. 원본 코드/골든셋/CI/CD 수정하지 않음.

- 임시 Git 저장소로 sparse checkout 및 .env 제외 실검증: tuning의 상위 예제/ignore 및 학습 파일만 존재, backend/frontend 하위 파일 제외, 실제 .env 미추적.

## main 재대조 및 후보 수정
- 현재 main에서 직접 확인한 카탈로그 FNV `49753c07`, 선택 프롬프트 FNV `7472a441` 일치. 공식 질문 71건의 보호 지문 일치. 원래 데이터 출처 커밋은 그대로 유지.
- task registry blob `ae85541d18c6d52608abbeb8be5f02bde43a8222`, scenario registry blob `70915c2bf0d78663fa27b5f4cc99459910e917c5`, selector blob `c39ec903ea474bcb7fe148d9911b167abb5bce72` 확인. Primary 스키마와 최근/활성 문맥 전달 범위 변경 없음.
- API 모델 ID 및 선택적 reasoning effort는 00에서 설정. `.env.example`에는 OPENAI_API_KEY만 유지. 실제 운영 설정값 및 유료 API 응답은 확인하지 못함.
- 이전 ZIP과 data/ 파일의 byte-for-byte 비교 통과. 새 후보 및 API reasoning 모의 검증 포함 22개 테스트 통과.


## 공용 tuning 환경으로 변경한 이번 검증

기준 입력: `supervisor_tuning_main_compatible.zip`. 기존 main 대조 이력과 데이터 출처를 그대로 유지하며 이번 작업에서는 GitHub를 수정하지 않았습니다.

- `tuning/setup.sh`, `tuning/requirements.txt`를 공용 루트에 배치. 가상환경은 `tuning/.venv`, 커널은 `mle-tuning` (`MLE Tuning (shared .venv)`). 공용 설치는 Supervisor 테스트를 자동 실행하지 않으며 향후 다른 튜닝 프로젝트에도 사용 가능합니다.
- 기본 HF_HOME을 `tuning/hf_cache`로 변경하고 공유 커널에 등록. 외부 HF_HOME 지정 허용. 기존 하위 `.venv`/cache/runs는 자동 삭제·이동하지 않음.
- `.env.example`의 OPENAI_API_KEY 단일 항목 유지. 실제 `.env`는 ZIP에 포함하지 않고 기존 파일을 덮어쓰지 않음. 별도 `.gitignore` 제거, 루트 추가 규칙 안내.
- 공용 setup 모의 실행 테스트 3개 통과: 다른 작업 디렉터리 및 공백 경로에서 루트 설치, 재실행 시 기존 .venv 및 .env 보존, 공유 커널/requirements 경로, HF_HOME override, 비정상 기존 .venv 보호. 실제 pip 호출은 모의 처리.
- Supervisor 데이터/계약/API/워크플로 테스트 23개 통과(기존 22개 + 공용 HF_HOME 테스트 1개). 총 26개.
- 7개 노트북 nbformat 검증, 공용 커널 metadata 확인, 23개 코드 셀 컴파일 통과.
- 00_environment CPU preview 전체 코드 실행: 3,648건 검수 성공, 설정 파일 변경 및 runs 생성 없음.
- 원본 ZIP과 data/ 파일 9개 byte-for-byte 일치, 모델/학습 설정 및 핵심 학습·평가 코드 동일 확인. workflow.py 변경은 HF_HOME 기본 경로만 적용.
- 임시 Git 저장소 sparse checkout `tuning` 실검증: 공용 setup/requirements 및 하위 학습 데이터 존재, backend/frontend 하위 파일 제외. 루트 ignore만으로 .env, .venv, hf_cache, runs, checkpoints, .ipynb_checkpoints, wandb 제외. 실제 원격 GitHub checkout은 실행하지 않음.
- `bash -n tuning/setup.sh` 통과. 최종 ZIP 무결성 및 금지 산출물 제외 검사 통과.

실제 RunPod 의존성 다운로드 및 CUDA 설치, 모델 다운로드, GPU 학습, 유료 OpenAI API 요청은 이번에도 수행하지 않았습니다. 핵심 의존성 버전은 기존 설정을 유지하며 전체 transitive lock은 포함하지 않습니다. 기존 패키지의 라이선스·GPU·운영 연동 검증 조건은 동일합니다.

## 2026-12-21: learned_no_catalog_v2 (current package)

- 기준 main: `dea179fb8f06a20c9828c8aaa8d81c42370431b1` (PR #138). 기존 선택 카탈로그/프롬프트, task/scenario registry, selector 및 공식 골든셋 blob을 재대조했습니다. 실제 운영 호출은 최초 선택에서 recent/active context를 사용하고 reference_context를 직접 전달하지 않는 것을 확인했습니다.
- 학습 및 최종 튜닝 추론에서 카탈로그 설명과 전체 선택 ID 목록을 제거했습니다. 일반적인 wire format만 남기며, 서버의 기존 검증 계약은 유지합니다. 운영 API/zero-shot baseline에는 원래 카탈로그를 사용하고, 최종 matched baseline은 설명 없는 입력과 동일 정밀도로 별도 비교합니다.
- 기존 data 파일 8개(README 제외) byte-for-byte 보존. 추가 합성 데이터 79건(41/17/21), 최종 train/dev/test 3031/398/298, 합계 3727. 모든 분할에서 53 선택 ID, 15 전략, 5 Route, 0~4개 선택 포함. 기존 원본 패턴 및 출처 분할 격리, manifest/지문 검사 통과. 스모크 dev 12건: 0/1/2/3/4개 선택 각각 4/5/1/1/1건, Route 5종 모두 포함.
- 공식 원본 질문/정답 71건의 Primary projection 별도 검증, 3건의 복수 허용 정답 유지. 모든 원본 골든셋 상태는 review_required. SUP-FULL-V8-51 정답의 정책 자격 선택 누락 가능성은 보고서에 명시했으며 임의 정정하지 않았습니다. 후속 기억/프로필 fixture를 강제로 Primary에 넣지 않았고, E2E 평가로 해석하지 않습니다.
- `python -m unittest test_primary test_workflow test_revision -q`: 28개 통과. 모의 모델/API로 후보 선택, 예비/전체 학습, 독립 시험과 공식 평가, 7종 Markdown/JSON 보고서, Adapter export 및 변조 검출 연결 테스트 포함. `python -m unittest test_setup -q`: 3개 통과. `bash -n setup.sh` 통과.
- Notebook 7개 nbformat 검증 및 코드 셀 33개 AST 검사 통과. 각 Notebook의 목적, 설정, 해석, 보고서 생성 설명을 한국어로 구성했습니다. CPU preview/report 생성 결과는 배포 ZIP에서 제외했습니다.
- 최종 학습 50 optimizer steps 및 마지막 step 체크포인트/검증, 명시적 실패 제외, GPU/BF16/NF4 및 tokenizer preflight 추가. 실제 RunPod CUDA 설치/모델 다운로드/유료 API 호출/학습/추론 성능은 미검증입니다. 모델 실행 가능 여부와 시간/비용은 스모크 결과로 판단해야 합니다.
- 기존 main의 backend, CI/CD, 루트 .gitignore 및 공용 .env는 수정하지 않았습니다. 독립 ZIP만 제공하며 새 run 이름으로 실행해야 합니다. 보고서는 측정값만 정리합니다. 합성 데이터의 의미 정답 전수 전문가 검수나 실사용 일반화 보장은 하지 않습니다.

## RunPod stability follow-up (PR #139, fe13d96b)

This patch addresses the observed `.env.example` / `test_setup` mismatch and the `openai_model` guard in notebook 01. The shared env can now supply the API model when the saved value is blank. A new explicit shortlist confirmation restores the 02 → 03 dependency. Other guarded notebook actions, configuration validation, per-run locking, local row-level journals, API revision conflict handling, and checkpoint/export recovery are covered by regression tests.

- Baseline: all source files from the prior selection-v2 package match the main Git blob hashes except `.env.example`, which was reconstructed exactly from the main blob before producing this patch.
- Existing tests: 3 setup + 28 supervisor tests; added 11 stability tests (42 total). The stability tests use mocked local inference, API calls and default notebook execution. The supervisor suite also passed with a separately edited `configs/run.json`, demonstrating that tests do not assume the user's active run is the default.
- Seven notebooks / 33 Python cells checked; all seven default notebook workflows executed in a temporary CPU test directory, generating their reports without real API calls or GPU training. The original 3,727 synthetic rows and 71 official projected source cases, catalog, selection instructions and no-catalog training contract are unchanged.
- Actual RunPod logs supplied by the user show BF16 and NF4 CUDA checks passed on A40 before this patch. This does not establish real model loading, chat-template compatibility, actual training, inference quality, checkpoint tensor integrity, paid API access or full experiment success after the patch. Run `prepare_run.py` and then the smoke experiment on RunPod.
- Old frozen runs have a different code fingerprint; keep their results, use a new run name. No backend, CI/CD, model roster, dataset or root `.gitignore` change.

## Numbered-stage layout refactor (main PR #140, 19880e92)

- Before: 29 files directly under supervisor_tuning, seven notebooks, 33 code cells, 13,484 Markdown characters. After: one direct file (README), six numbered stage folders, 31 code cells, 3,928 Markdown characters. Benchmark and shortlist confirmation are combined; final training, held-out testing and results stay separate.
- Preserved all 3,727 examples, 71 official projections, all JSON data/manifest bytes, configuration bytes and source pattern bytes. In a disposable copy, both relocated dataset builders regenerated exactly matching JSON data files. No backend, CI, or Git exclusion changes.
- Existing 39 Supervisor tests passed with imports relocated; five added layout/auth tests passed (44 Supervisor tests). Shared Linux setup tests: 3 passed. Notebook schema and all 31 code cells validated. All six default notebooks ran without model/API calls; default execution from the numbered directory was tested. Mock full workflow exported an inference package imported in isolation; run recovery is included in export.
- Explicit public-model anonymous access and gated-model authenticated access are now consistent in CLI, model revision resolution, tokenizer and weight loading. Invalid API keys can be replaced with --refresh-api-key. Actual RunPod HF/API access still requires live validation; the prior Qwen ValueError cause is not proven. Real GPU inference/training remains unverified. Existing frozen runs have different code fingerprints, so a new run name is necessary; old runs remain untouched.
- New entry point: `00_environment/prepare_run.py`; reports have six new stage names for new runs. The preceding verification history describes the previous layout and should not be used as the current command reference.
