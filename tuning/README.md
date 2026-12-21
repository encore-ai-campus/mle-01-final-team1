# Model Tuning — 공용 실행 환경

`tuning/`은 기존 백엔드와 독립된 공용 튜닝 프로젝트 루트입니다. 하위 프로젝트마다 가상환경을 만들지 않고 이 폴더의 환경을 함께 사용합니다.

```text
tuning/
  .env.example            # OPENAI_API_KEY, OPENAI_MODEL 예시 (실제 비밀값 없음)
  .env                    # 로컬에서 생성, Git 제외
  setup.sh                # 공용 Linux/RunPod 설치 및 커널 등록
  requirements.txt        # 공용 Python 의존성
  .venv/                  # 설치 시 생성 (공유)
  hf_cache/               # 모델 캐시 (공유)
  supervisor_tuning/      # 자체 Notebook, 데이터, 코드, configs, runs
```

## Git에서 가져오기 / RunPod 설치

기존 저장소에 `tuning/`을 커밋한 후 RunPod 터미널에서 실행합니다. 비공개 저장소는 먼저 GitHub 인증을 구성하십시오.

```bash
cd /workspace
git clone --depth 1 --single-branch --branch main --filter=blob:none --sparse \
  https://github.com/encore-ai-campus/mle-01-final-team1.git
cd mle-01-final-team1
git sparse-checkout set tuning
cd tuning
bash setup.sh
nano .env
```

Cone-mode sparse checkout은 저장소 메타데이터 및 루트 파일(기존 `.gitignore` 포함)을 일부 함께 가져오지만 backend/frontend 하위 파일은 가져오지 않습니다. ZIP으로 `tuning/`만 복사하는 방식도 지원합니다. `setup.sh`는 호출한 현재 디렉터리와 관계없이 스크립트가 위치한 `tuning/`에 설치하며, 기존 Linux `.venv`와 `.env`를 재사용합니다. Python 3.10~3.12와 호환 NVIDIA 드라이버가 필요합니다. 기본은 torch 2.8.0 / torchvision 0.23.0, cu128입니다. 필요한 경우 `PYTHON_BIN`, `TORCH_VERSION`, `TORCHVISION_VERSION`, `TORCH_INDEX_URL`을 조정합니다. 가상환경을 다른 머신/OS에서 복사해 사용하지 마십시오.

`tuning/.env`에는 `OPENAI_API_KEY=실제키`와 `OPENAI_MODEL=운영_API_모델_ID`를 입력할 수 있습니다. 이미 `configs/run.json`에 명시된 모델 ID가 있으면 우선하고 비어 있을 때 공유 환경값을 사용합니다. 실제 키는 Git/ZIP에 넣지 않습니다. JupyterLab에서 하위 프로젝트의 노트북을 열고 **MLE Tuning (shared .venv)** 커널을 선택합니다. CLI로 실행할 때는 `tuning/`에서 `source .venv/bin/activate`를 사용합니다. Hugging Face 캐시 기본값은 `tuning/hf_cache`이며, 설치 시 외부 `HF_HOME`을 지정하면 해당 경로를 공유 커널에 등록합니다. Gemma 등 gated 모델 인증 시 설치 때 출력된 HF_HOME을 사용하십시오. 기본 경로로 설치했다면 `HF_HOME="$PWD/hf_cache" .venv/bin/hf auth login` (tuning 디렉터리에서 실행)입니다. 모델별 라이선스는 별도로 확인합니다.

## Git 제외 규칙

별도 `tuning/.gitignore`는 두지 않습니다. 기존 저장소 루트 `.gitignore`에는 이미 `.env`, `.venv`, Python 캐시 등의 제외 규칙이 있으므로, 아래 블록만 누락된 경우 추가하십시오. 루트 `.gitignore`를 통째로 교체하지 않습니다.

```gitignore
# Local model tuning artifacts
/tuning/**/.ipynb_checkpoints/
/tuning/**/runs/
/tuning/**/hf_cache/
/tuning/**/checkpoints/
/tuning/**/wandb/
```

이전 ZIP을 덮어씌운 경우, 더 이상 쓰지 않는 `tuning/.gitignore`, `tuning/supervisor_tuning/setup.sh`, `tuning/supervisor_tuning/requirements.txt`는 직접 제거하십시오. 이전 하위 `.venv`/HF cache는 자동 삭제·이동하지 않습니다. 새 커널에서 정상 실행을 확인한 후 불필요한 환경 및 캐시를 정리할 수 있습니다. 이전 `runs/`와 데이터는 보존합니다.

## 하위 프로젝트

- [supervisor_tuning](supervisor_tuning/README.md): Supervisor Primary 선택 모델 비교, SFT, 독립 시험.
- 이후 하위 프로젝트도 공용 requirements 및 커널을 사용합니다. 새로운 의존성은 공용 requirements에 추가하기 전에 기존 프로젝트 호환성을 확인합니다. 실험 설정, 데이터와 산출물은 각 프로젝트에서 관리합니다.

Supervisor 검증은 공용 환경 설치 후 해당 폴더에서 별도로 실행합니다.

```bash
cd supervisor_tuning
../.venv/bin/python -m unittest test_primary test_workflow test_revision test_stability -q
```

GPU 라이브러리의 핵심 버전을 고정했지만 전이 의존성 전체 lock은 제공하지 않습니다. 실제 RunPod CUDA 설치 및 학습은 스모크 실험으로 확인해야 합니다.

## Supervisor v2

Use a new `smoke_v2_01` / `full_v2_01` run; the learned model no longer receives catalog descriptions. Every notebook generates a Markdown/JSON report. See [Supervisor README](supervisor_tuning/README.md). Existing `.env`, `.venv`, model cache and old run directories are preserved. Back up local `configs/run.json` before overlaying a new package and re-enter the production model in notebook 00. The existing root `.gitignore` already excludes new report/adapter outputs under `runs/`.

## RunPod 안정화 패치 이후

이미 설치한 환경에서는 `setup.sh`를 다시 실행할 필요 없이 다음 명령으로 설정과 GPU 연산을 검증할 수 있습니다.

```bash
cd /workspace/mle-01-final-team1/tuning/supervisor_tuning
../.venv/bin/python prepare_run.py --configure --gpu --hf-check
```

`--configure`는 실제 값이 없을 때만 모델 ID와 API 키를 요청하고, gated 모델의 조건 확인은 사용자에게 명시적으로 묻습니다. API 키를 출력하지 않으며 기존 `.env`의 다른 값을 보존합니다. `--hf-check`는 작은 모델 설정 파일 접근만 검사합니다. `--api-check`는 선택적으로 모델 메타데이터 접근을 확인하지만 Responses 생성 호환성을 보장하지 않습니다. `--configure` 없이 실행하면 저장된 설정을 확인하기만 합니다. 이전 frozen run과 설정/코드가 다르면 새 이름을 사용합니다.
