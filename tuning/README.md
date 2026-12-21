# Model Tuning — 공용 실행 환경

`tuning/`은 백엔드와 독립된 공용 실행 환경이다. 여러 튜닝 프로젝트가 `.venv`, `.env`, Hugging Face 캐시를 공유한다. Supervisor의 순서와 실행 방법은 [Supervisor 안내](supervisor_tuning/README.md)를 참고한다.

## 최초 설치 (RunPod Linux)

Python 3.10~3.12, CUDA/BF16 지원 NVIDIA GPU가 필요하다. 기본 PyTorch 2.8.0 + torchvision 0.23.0 (cu128). 지원되는 드라이버와 A40 48GB를 권장하며 실제 학습 가능 여부는 smoke로 검증한다.

```bash
cd /workspace
git clone --depth 1 --single-branch --branch main --filter=blob:none --sparse \
  https://github.com/encore-ai-campus/mle-01-final-team1.git
cd mle-01-final-team1
git sparse-checkout set tuning
cd tuning
bash setup.sh
.venv/bin/python -m unittest test_setup -q
cd supervisor_tuning
../.venv/bin/python -m unittest discover -q
```

이미 Clone했다면 저장소 루트에서 `git pull --ff-only origin main`으로 업데이트한다. Sparse checkout은 루트 일부 파일도 가져온다. `setup.sh`는 기존 Linux `.venv` 및 `.env`를 재사용하고 공유 커널 **MLE Tuning (shared .venv)** 을 등록한다. 다른 OS의 `.venv`를 복사하지 않는다. 필요 시 `PYTHON_BIN`, `TORCH_VERSION`, `TORCHVISION_VERSION`, `TORCH_INDEX_URL`을 설정한다. 핵심 GPU 라이브러리는 버전을 고정하지만 전이 의존성 전체 lock은 아니다.

## 설정과 인증

`tuning/.env`에 `OPENAI_API_KEY`와 `OPENAI_MODEL`을 저장한다. 키를 노트북이나 Git에 넣지 않는다. HF 모델 사용 조건 동의 및 인증은 실제 계정으로 진행한다. 설치에 표시된 `HF_HOME`과 동일한 캐시에서 로그인한다. 예: `HF_HOME="${HF_HOME:-$PWD/hf_cache}" .venv/bin/hf auth login` (tuning 루트 기준).

```bash
cd /workspace/mle-01-final-team1/tuning/supervisor_tuning
../.venv/bin/python 00_environment/prepare_run.py --configure --profile smoke --gpu --hf-check --api-check
```

OpenAI 401로 키를 다시 입력해야 하면 `--refresh-api-key`를 추가한다. 공개 Qwen은 익명 접근, Gemma는 인증 접근을 검사한다. metadata/config 검사 성공은 실제 생성이나 학습 성공을 보장하지 않는다.

## 보존 규칙

`.env`, `.venv`, HF cache, `runs/`와 사용자 설정은 로컬 자산으로 유지한다. 기존 루트 `.gitignore`를 사용한다. 새 학습 프로젝트별 가상환경이나 별도 CI는 추가하지 않는다. 패치 후 기존 frozen run의 코드 해시가 달라지면 새 실험 이름을 사용하고 이전 결과를 보존한다. `configs/run.json`에 로컬 수정이 있다면 Git pull 전 해당 파일만 별도로 백업한다. 커널 재시작 후 번호 폴더의 노트북을 연다.
