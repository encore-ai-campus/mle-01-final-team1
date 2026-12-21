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

## 3. Learned selection contract (v2)

**Target:** `supervisor_primary` only. The tuned model learns the mapping from the user's question and recent/active consultation context to the existing IDs. At training and inference, the learned model receives neither the catalog definitions nor an ID list. `primary_data.LEARNED_PROMPT` supplies only the generic JSON wire format and route names. The existing catalog is retained for server-side validation and catalog-aware baselines; do not add it to the tuned model's input.

```json
{"route":"template","selections":[{"template_id":"contract_switch"}]}
```

54 registered templates, 53 selectable IDs (`custom` excluded), 15 strategy IDs, 5 routes, maximum four distinct selections and one strategy. No branch suffix, financial answer, extraction fields, or execution plan. The active consultation can contain actual existing template IDs, objective and scenarios; this is conversation state, not the selection catalog.

Compatibility checked against main `dea179fb8f06a20c9828c8aaa8d81c42370431b1` (PR #138). Original data source commit `7a56912243c039f770cc8e21b9cd379d1e9ec7a8` and original catalog/prompt fingerprints are preserved. The production primary contract is unchanged. The current runtime does not provide `reference_context` before the first selection; this experiment tests actual recent/active input and does not invent a memory-resolution step.

## 4. Data and validation

| Partition | Original | Composition/recent-only extension | Effective |
|---|---:|---:|---:|
| train | 2990 | 41 | 3031 |
| dev | 381 | 17 | 398 |
| test | 277 | 21 | 298 |
| Total | 3648 | 79 | 3727 |

The original files and manifest remain byte-for-byte intact. The extension combines independent, labeled requests from the **same source partition only** and adds recent-only follow-ups. Provenance and hashes are recorded in `composition_manifest.json`; regenerate with `build_composition_extension.py` after intentionally changing the core dataset. It is additional synthetic coverage, not independent human annotation. All three effective partitions contain all 53 labels, 15 strategies, 5 routes and cardinalities 0--4. The 12-row smoke dev covers all routes and cardinalities, with active/recent-only examples. Normalized exact-question and pattern group isolation is checked; semantic near-duplicate absence is not guaranteed.

`official_primary_source.json`: separate 71 original question/decision-oracle projections, protected by fingerprints, never appended to train/dev. The final official evaluation accepts allowed routes/selection sets and removes `@branch` suffixes without inventing extra labels. All 71 source gold statuses are `review_required`. Original oracle disagreements are not silently corrected. Memory/profile fixtures are not projected into primary model input. This is a forced first-stage test, not production E2E.

## 5. Experiment order

| Notebook | Purpose |
|---|---|
| 00 | Data coverage, shared environment, GPU/NF4/tokenizer preflight and frozen configuration |
| 01 | OpenAI and local BF16 catalog-aware zero-shot baselines on the same dev |
| 02 | Rank and confirm up to two successful local models by dev exact, macro-F1, validity, latency |
| 03 | Identical no-catalog LoRA16 pilots, then LoRA32/NF4 QLoRA16 method comparison on winner |
| 04 | New full adapter from original pinned model, 3031 rows, 3 epochs; checkpoint every 50 optimizer steps and last step |
| 05 | Separate synthetic 298 and official 71 held-out tests after model freeze |
| 06 | Matched-precision no-catalog learning delta, production reference, all-ID/slice analysis, optional manual inference and export |

Use `PROFILE='smoke'`, `RUN_NAME='smoke_v2_01'` first (12 dev, 32 pilot train, 2 steps). Use `prepare_run.py --configure --gpu` to resolve the actual OpenAI model/key and explicitly review gated model terms. Existing explicit `run.json` values win; empty model ID falls back to `tuning/.env` or process environment. In 00, `APPLY_CONFIG=True` is only needed for deliberate edits. `OPENAI_REASONING_EFFORT` should match the actual production Decision configuration, or remain None. Enable `RUN_PREFLIGHT` before the GPU experiments. The smoke profile cannot execute full training or held-out tests. For a new full run use `PROFILE='full'`, `RUN_NAME='full_v2_01'` (398 dev, 600 pilot, 3031 final train). Do not reuse old catalog-trained runs.

All paid/GPU switches are off by default. Set each `RUN_*` or `CONFIRM_*` explicitly. The local failure journal records exception types; `EXCLUDE_FAILED_BASE`, `EXCLUDE_FAILED_COMMON`, `EXCLUDE_FAILED_METHOD` require a recorded failure and explicit reason before the relevant selection freeze. Do not silently drop unsuccessful candidates. API transport failures stop paid execution; completed rows are journaled. Set `RESUME=True` for existing matching training checkpoints. Local evaluation results journal each completed row and resume the remaining rows. Incomplete checkpoint/export folders are preserved and require inspection. Same-run concurrent writers are blocked. Use a new run name if code, data or settings change.

## 6. 모델·학습 방법

| 키 | 모델 | 특징 |
|---|---|---|
| qwen4 | Qwen/Qwen3-4B-Instruct-2507 | 기존 추천, 4B 비추론 |
| qwen8 | Qwen/Qwen3-8B | 더 큰 모델, 비추론 모드 |
| gemma4 | google/gemma-3-4b-it | 다른 아키텍처, 텍스트 입력만 사용 |

모델은 원래 instruction-tuned 모델이며 파인튜닝 전 baseline입니다. 모델 ID/실험 대상은 `configs/models.json`에서 변경 가능하며 등록된 지원 family 안에서 사용합니다. Qwen3.5-4B는 현 고정 Transformers 4.56.2 환경과의 호환성을 검증하지 못해 기본 후보에서 제외했습니다. 모델 라이선스 검토가 필요한 `gemma4`는 실제 약관을 확인한 뒤 00의 `LICENSE_REVIEWED`에 추가하십시오. Gemma의 gated 다운로드에는 HF 계정의 약관 동의 및 `hf auth login`이 필요할 수 있습니다. 공용 캐시와 동일한 HF_HOME으로 인증하는 명령은 상위 README를 참고하십시오. HF 자격증명을 `.env`에 추가할 필요는 없습니다. 인증/사용 조건을 충족하지 못하는 모델은 로딩되지 않습니다. 실제 실패/차단 기록과 명시적 제외 사유를 남긴 후 진행합니다. 라이선스 확인 값을 바꿀 경우 이미 frozen run은 새 이름으로 시작합니다.

공통 SFT: completion-only loss, LoRA rank 16/alpha 32, rank 32/alpha 64 또는 4-bit NF4 QLoRA rank 16/alpha 32, BF16, 1e-4, batch 1, grad accumulation 8, 최대 8192 tokens, gradient checkpointing. 실제 길이가 초과되면 잘라내지 않고 중단합니다. 모델의 실제 HF revision을 고정하여 기록합니다. 최종 방법 선정은 dev 기준입니다. 48GB로 모든 모델 및 학습 조합이 실행된다는 보장은 없으며 스모크로 확인합니다.

## 7. Fair comparison and reporting

The zero-shot local and OpenAI free baselines use the same catalog-aware prompt. The production OpenAI strict baseline uses the original production prompt plus schema enforcement. These are operational/zero-shot references, not controlled measures of the learned-model improvement. The final **matched base and tuned model both omit the catalog and use identical precision, decoding, question/context, and scoring**. If QLoRA is selected, the matched base is NF4. The initial BF16 base + catalog is retained separately. Raw invalid output is never repaired. Latency scopes differ (warm local generation/decode vs API round trip). Official uses the strict production API by default, free API only if strict evaluation is disabled.

Every notebook's final cell writes `runs/<run_name>/reports/<notebook>.md` and `.json`. Re-run that cell after partial execution to summarize saved results without new paid calls. Missing results are not scored. The final report includes all 53 IDs (support, TP/FP/FN, precision/recall/F1), all route and cardinality/context slices, matched-base deltas, raw errors and regression rows. Unsupported labels are distinguished by zero support. CSV details and API token usage are recorded. GPU cost is a stage-time estimate, not a billing statement. `06` includes an optional new-question inference cell with no gold answer or catalog descriptions.

After both final tests complete, `EXPORT=True` in 06 creates `runs/<run_name>/adapter_export.zip` with the exact tested adapter, pinned base model/revision, `inference_contract.json`, `inference_prompt.txt`, server-only registry/schema, inference helpers and reports. No actual API key, full base weights, or HF cache. The tested adapter digest is checked at export.

The production Supervisor has not been changed. A later integration patch must dispatch only `supervisor_primary` to the local model with the exported learned prompt and no catalog; keep `supervisor_extraction` and the downstream compiler/validation unchanged. Passing this test is not equivalent to passing full E2E regression.

### API 요청 및 후속 확장

기본 strict 추가 평가 설정에서 정식 평가의 OpenAI 요청은 dev 398건 x 2 + test 298건 x 2 + 공식 71건 = 1,463건(스모크, 실패 재실행 제외)입니다. 실제 비용은 입력/출력 토큰과 모델 요금에 따릅니다. 지금은 선택 전용 SFT이며 구조화 필드 추출/정규화는 학습하지 않습니다. 이후 추출용 별도 Adapter 또는 선택 데이터를 함께 재학습하는 다중 과제 실험은 별도 프로젝트에서 진행합니다.

## RunPod 안정화 / 오류 복구

- `prepare_run.py --configure --gpu --hf-check`: 공용 설정, 데이터 해시, GPU BF16/NF4 및 선택적 HF config 접근 검사. 가중치 다운로드/유료 생성은 하지 않습니다. `--api-check`는 선택적인 모델 메타데이터 GET입니다.
- 00: 설정 확인. 01: `RUN_OPENAI`, `RUN_GPU` 활성화. 02: 결과 검토 후 **`CONFIRM_SHORTLIST=True`**. 03: 공통 LoRA16 학습 → `CONFIRM_PILOT_MODEL=True` → 추가 학습 방법 → `CONFIRM_FINAL_CHOICE=True`. 모든 스위치는 비용이 드는 작업을 자동 실행하지 않습니다. 04~06은 full run 전용 결과를 읽으며 smoke에선 미완료를 정상 안내합니다.
- 새 설정을 적용하거나 패치 후에는 기존 노트북 커널을 종료/재시작합니다. 같은 실험의 여러 GPU/API 셀을 동시에 실행하지 않습니다.
- `RESUME=True`는 완전한 마지막 체크포인트에서만 이어갑니다. 손상/불완전한 체크포인트 또는 임시 export를 자동 삭제하지 않습니다. 안내된 디렉터리를 백업하고 완전한 체크포인트를 확인한 뒤 다시 실행합니다. API 모델 버전이 달라지면 혼합 평가를 중단합니다.
- 기존 선택 계약, 카탈로그 없는 학습 프롬프트, 데이터 분할과 공식 골든셋은 유지합니다. 이 패치는 운영 서버 및 CI/CD를 변경하지 않습니다.
