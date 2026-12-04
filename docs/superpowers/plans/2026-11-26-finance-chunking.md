# Finance Chunking Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a reproducible finance evidence and chunk manifest from the processed product, rate, loan, and youth-policy JSON files so approved golden-set items can point to stable answer chunks and later retrieval/RAGAS evaluations can measure evidence recall.

**Architecture:** Read the existing `data/processed/*.json` snapshots without changing them. Convert each logical answer-bearing record into deterministic evidence rows and retrieval chunks with stable IDs, source paths, typed metadata, and explicit missing-value status. Keep chunk creation independent from embeddings and Neo4j so the same manifest can later feed vector, graph, and hybrid evaluation.

**Tech Stack:** Python 3.12 bundled project runtime, JSONL, standard library only for the first version, pytest.

**Spec:** The finance GraphRAG evaluation pipeline design supplied in the current chat, especially the sections on answer structure, product/policy chunking, VECTOR/GRAPH/HYBRID evaluation, and golden-set evidence fields.

## Global Constraints

- Use the existing processed snapshots as inputs; do not overwrite raw or processed source data.
- Preserve `null` and status fields; never convert missing values into zero, unlimited, or eligibility approval.
- Use deterministic IDs so rerunning the builder produces the same `evidence_id` and `chunk_id` for unchanged inputs.
- Keep product, disclosure, rate-option, policy-condition, policy-benefit, and policy-application information distinguishable.
- Preserve source file and record paths for later human review and citation verification.
- Do not add embeddings, Neo4j loading, or agent integration in the first chunking change.

## Review Focus

- A rate chunk must not mix different terms or rate types; test a 12-month option against a 24-month option.
- A policy chunk must preserve unknown application periods and missing submission documents; test missing values without inventing defaults.
- Re-running the builder must produce identical IDs and no duplicate records; test deterministic output.
- Every chunk must retain a source file and source path; test malformed or missing source fields with a visible report entry.
- Structured data chunks must remain usable as exact evidence; test that numeric values, units, and status fields survive serialization.

### Task 1: Define the chunk and evidence contracts

**Files:**
- Create: `backend/services/chunk_contracts.py`
- Test: `backend/tests/test_chunk_contracts.py`

**Interfaces:**
- Produces typed helpers or validation functions for evidence rows and chunk rows.
- Required fields include IDs, dataset, chunk type, text, source file, source path, record ID, and metadata.

- [ ] **Step 1: Write failing tests** for required fields, stable ID format, and preservation of numeric values and missing-value status.
- [ ] **Step 2: Run** `cd backend; uv run pytest tests/test_chunk_contracts.py -q` and confirm the tests fail because the contract module is missing.
- [ ] **Step 3: Implement** the smallest validation and serialization helpers.
- [ ] **Step 4: Re-run** the focused tests and confirm they pass.

### Task 2: Build product and rate-option evidence chunks

**Files:**
- Create: `backend/services/finance_chunk_builder.py`
- Test: `backend/tests/test_finance_product_chunks.py`

**Interfaces:**
- `build_product_chunks(processed_dir: Path, datasets: list[str] | None = None) -> tuple[list[dict], list[dict]]`
- Product chunks cover common product/disclosure information.
- Rate chunks cover one rate option per chunk and retain product ID, disclosure month, term, rate type, rate basis, and missing-value status.

- [ ] **Step 1: Write failing tests** for deposit, savings, and loan fixtures: one product chunk, one rate chunk per option, separate terms, and source paths.
- [ ] **Step 2: Run** the focused tests and verify the expected failures.
- [ ] **Step 3: Implement** deterministic evidence and chunk IDs derived from dataset, record ID, source path, and chunk type.
- [ ] **Step 4: Re-run** the focused tests and confirm they pass.

### Task 3: Build youth-policy evidence chunks

**Files:**
- Modify: `backend/services/finance_chunk_builder.py`
- Test: `backend/tests/test_finance_policy_chunks.py`

**Interfaces:**
- `build_policy_chunks(processed_dir: Path) -> tuple[list[dict], list[dict]]`
- Each policy keeps the same `policy_id` across overview, eligibility, benefit, and application chunks.
- Missing application period, URL, and submission-document fields remain explicitly unknown/not-provided.

- [ ] **Step 1: Write failing tests** for policy overview, eligibility, benefit, and application chunks, including missing-field behavior.
- [ ] **Step 2: Run** the focused tests and confirm they fail for the missing implementation.
- [ ] **Step 3: Implement** policy chunk construction with source paths and typed metadata.
- [ ] **Step 4: Re-run** the focused tests and confirm they pass.

### Task 4: Add the reproducible build command and report

**Files:**
- Create: `scripts/build_finance_chunks.py`
- Test: `backend/tests/test_chunk_build_cli.py`
- Output: `data/processed/evidence.jsonl`
- Output: `data/processed/chunks.jsonl`
- Output: `data/processed/chunk_build_report.json`

**Interfaces:**
- CLI accepts `--project-root`, `--processed-dir`, `--output-dir`, and optional `--limit-per-dataset` for sample generation.
- The report records counts by dataset and chunk type, duplicate IDs, missing source metadata, and warning counts.

- [ ] **Step 1: Write failing tests** for a limited sample build, JSONL output, deterministic rerun, and report counts.
- [ ] **Step 2: Run** the focused tests and verify the expected failure.
- [ ] **Step 3: Implement** the CLI and atomic JSONL/report writes without changing input files.
- [ ] **Step 4: Run a sample build** with five records per dataset and inspect the generated rows.
- [ ] **Step 5: Run the full build** only after sample review is accepted.

### Task 5: Connect the manifest to golden-set fields

**Files:**
- Modify: `backend/agent/supervisor/testing/` only if the existing evaluator contract requires it.
- Create: `scripts/evaluation/validate_finance_evidence_refs.py`
- Test: `backend/tests/test_finance_evidence_refs.py`

**Interfaces:**
- Validate that every `expected_evidence_ids` and `expected_source_chunk_ids` in a finance golden-set row exists and that chunk/evidence source metadata agrees.
- Do not generate or approve questions automatically; this task only validates references before human review/finalization.

- [ ] **Step 1: Write failing tests** for valid references, missing IDs, and evidence/chunk mismatch.
- [ ] **Step 2: Run** the focused tests and confirm they fail.
- [ ] **Step 3: Implement** reference validation and a readable error report.
- [ ] **Step 4: Run** the full relevant test suite and inspect a sample finance golden-set validation.

## Definition of Done

- A sample build produces readable product, rate-option, and policy chunks with stable IDs.
- A full build can be rerun without changing IDs or duplicating rows.
- Every chunk has source metadata and preserves missing-value status.
- A future golden-set row can point to `reference`, `expected_facts`, `expected_evidence_ids`, and `expected_source_chunk_ids`.
- No claim is made yet about embedding quality, Neo4j retrieval, router accuracy, or RAGAS scores; those are later evaluation stages.
