# 데이터 유지보수 전용

이 폴더는 일반 학습 시 실행하지 않는다. 소스 패턴, 수동 hard cases, supplemental 원본을 보관한다. `export_catalog.py --repo <repository> --out <review-directory>`는 백엔드 Python에서 운영 카탈로그를 내보낸다. 새 카탈로그는 정답/계약을 검토하고 의도적으로 교체해야 한다. `build_dataset.py`는 형제 `data/`의 코어 파일/manifest를 다시 생성하며 `build_composition_extension.py`는 추가 합성 데이터를 다시 생성한다. 반드시 작업 복사본에서 실행한 뒤 분할·해시·정답을 확인한다. 공식 원본 oracle은 변경하지 않는다.
