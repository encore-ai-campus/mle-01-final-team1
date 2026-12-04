"""Extract ontology-checked S-P-O candidates from finance chunk JSONL with OpenAI."""

from __future__ import annotations

import argparse
import json
import os
from itertools import islice
from pathlib import Path
import sys
from tempfile import NamedTemporaryFile
from typing import Any, Iterator


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.services.llm_candidate_adapter import (  # noqa: E402
    LlmSettings,
    OpenAIJsonClient,
    RetryingJsonClient,
    UsageLedger,
)
from backend.services.llm_knowledge_extractor import (  # noqa: E402
    CHUNK_TYPES,
    extract_knowledge,
    load_relation_shapes,
)


def read_chunks(path: Path, types: set[str]) -> Iterator[dict[str, Any]]:
    with path.open(encoding="utf-8-sig") as handle:
        for number, line in enumerate(handle, start=1):
            if not line.strip():
                continue
            try:
                chunk = json.loads(line)
            except json.JSONDecodeError as exc:
                raise ValueError(f"청크 JSONL {number}행의 형식이 잘못됐습니다.") from exc
            if not isinstance(chunk, dict) or not isinstance(chunk.get("chunk_type"), str):
                raise ValueError(f"청크 JSONL {number}행에 chunk_type 문자열이 필요합니다.")
            if chunk["chunk_type"] in types:
                yield chunk


def write_report(path: Path, report: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as handle:
        temp = Path(handle.name)
        try:
            json.dump(report, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
            handle.close()
            temp.replace(path)
        finally:
            handle.close()
            temp.unlink(missing_ok=True)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--chunks", type=Path, required=True, help="build_finance_chunks.py의 chunks.jsonl")
    parser.add_argument("--ontology", type=Path, default=ROOT / "ontology" / "ontology_relations.csv")
    parser.add_argument("--output", type=Path, required=True, help="결과 JSON 경로")
    parser.add_argument("--chunk-type", choices=CHUNK_TYPES, action="append", help="여러 번 지정 가능")
    parser.add_argument("--limit", type=int, default=10, help="선택할 청크 최대 개수 (기본 10)")
    parser.add_argument("--model", help="OpenAI JSON 모드를 지원하는 모델")
    args = parser.parse_args(argv)
    if args.limit < 1:
        parser.error("--limit는 1 이상이어야 합니다.")
    if args.output.resolve() in (args.chunks.resolve(), args.ontology.resolve()):
        parser.error("--output은 입력과 다른 파일이어야 합니다.")

    try:
        shapes = load_relation_shapes(args.ontology)
        chunks = list(islice(read_chunks(args.chunks, set(args.chunk_type or CHUNK_TYPES)), args.limit))
        if not chunks:
            raise ValueError("선택 조건과 일치하는 청크가 없습니다.")

        from dotenv import load_dotenv

        load_dotenv(ROOT / "backend" / ".env", override=False)
        settings = LlmSettings.from_env()
        settings.model = args.model or os.getenv("FINANCE_LLM_MODEL") or os.getenv("OPENAI_MODEL") or settings.model
        settings.api_key = settings.api_key or os.getenv("OPENAI_API_KEY")
        if settings.provider != "openai":
            raise ValueError("지식 추출은 openai 공급자를 지원합니다.")
        ledger = UsageLedger()
        client = RetryingJsonClient(OpenAIJsonClient(settings), settings=settings, ledger=ledger)
        report = extract_knowledge(chunks, relation_shapes=shapes, client=client, model=settings.model)
        report["usage"] = ledger.as_dict()
        write_report(args.output, report)
    except (OSError, ValueError) as exc:
        print(f"지식 추출 실패: {exc}", file=sys.stderr)
        return 1
    except RuntimeError as exc:
        print(f"지식 추출 요청 실패: {type(exc.__cause__ or exc).__name__}", file=sys.stderr)
        return 1

    print(f"{report['status']}: 트리플 {len(report['triples'])}건, 제외 {len(report['rejections'])}건")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
