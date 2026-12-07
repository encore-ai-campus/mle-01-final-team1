# Supervisor Consultation Input Consent Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace the API-only consultation confirmation shortcut with a Supervisor-mediated intake flow that separates saveable profile candidates from consultation-only values, requires explicit confirmation, resumes the existing workflow, and preserves versioned approval writes.

**Architecture:** Add an API-owned intake coordinator that invokes the existing Supervisor `profile_agent` Tool in temporary mode and then uses the existing `ask_user` contract. Keep raw confirmation state server-side. After confirmation, persist the allowlisted scalar profile fields through `ProfileApprovalService`, then invoke the existing consultation workflow with the original server-held question.

**Tech Stack:** Python 3.12, FastAPI, existing Supervisor/LangGraph contracts, pytest, React/TypeScript/Vite.

**Spec:** `docs/history/superpowers/specs/2026-12-04-supervisor-consultation-input-consent-design.md`

## Global Constraints

- Do not modify Profile Agent implementation or Supervisor wire contracts beyond the API-owned adapter needed for intake.
- Never infer `birth_date` from `age`.
- Never classify planned/current savings as saved assets.
- Never perform a direct profile DB write from the intake coordinator or chat route; persistence remains inside `ProfileApprovalService`.
- Preserve the existing `/api/chat/approval` versioned approval path and existing clarification/session contracts.
- The confirmation response keeps `input_confirmation.fields` and `input_confirmation.labels` for frontend compatibility.

## Review Focus

- Age-only input must not create a `birth_date` candidate; covered by the intake classification test in Task 1.
- Monthly planned savings and current savings must remain consultation-only; covered by the classifier invariant test in Task 1.
- Temporary Profile Agent execution must be followed by Supervisor `ask_user`, not a direct API-only response; covered by the coordinator test in Task 2.
- Confirmation must use the server-held original question and must not accept client-supplied replacement values; covered by the session/API test in Task 3.
- Existing approval and clarification flows must remain unchanged; covered by focused regression tests and the full backend/frontend suites in Task 5.

### Task 1: Pin the intake classification contract

**Files:**
- Create: `backend/tests/test_consultation_intake.py`
- Modify: `backend/api/input_confirmation.py`

**Interfaces:**
- Consumes: existing `extract_inputs`, `parse_money`, confirmation field labels, `INCOME_FIELDS` policy.
- Produces: `classify_confirmation_fields(fields: dict) -> dict` and an extended confirmation payload with `profile_candidates`, `consultation_only`, and `save_consent_required`.

- [ ] **Step 1: Write failing tests**

  Add tests named `test_age_is_never_mapped_to_birth_date`, `test_planned_and_current_savings_are_consultation_only`, and `test_supported_current_profile_fields_are_approval_candidates`. Assert DB-field presence, approval support, and reasons explicitly.

- [ ] **Step 2: Run the focused tests to verify they fail**

  Run: `python -m pytest backend/tests/test_consultation_intake.py -q`

  Expected: FAIL because the classifier and extended response fields do not exist.

- [ ] **Step 3: Implement the minimum classification layer**

  In `backend/api/input_confirmation.py`, keep the existing extraction rules but add explicit classification metadata. Use the existing scalar profile allowlist for `approval_supported`. Do not add `birth_date` to any mapping. Preserve the existing `fields` and `labels` shape.

- [ ] **Step 4: Re-run the focused tests**

  Run: `python -m pytest backend/tests/test_consultation_intake.py -q`

  Expected: PASS for all classification tests.

### Task 2: Add the Supervisor-mediated intake coordinator

**Files:**
- Create: `backend/api/consultation_intake.py`
- Modify: `backend/tests/test_consultation_intake.py`

**Interfaces:**
- Consumes: `Supervisor`, `SupervisorPorts`, `build_input_confirmation`, and the authenticated server-held question.
- Produces: `prepare_consultation_confirmation(question: str, turn_id: str, ports: SupervisorPorts) -> dict | None` returning the confirmation payload plus a Supervisor `ask_user` result.

- [ ] **Step 1: Write failing tests**

  Add a test with an injected Profile Agent port that records calls. Assert the coordinator calls `profile_agent` with `operation=prepare`, `is_temporary=True`, and `change_requested=False`, then returns `status=waiting_for_user` with a pending Supervisor question and classification metadata.

- [ ] **Step 2: Run the test to verify it fails**

  Run: `python -m pytest backend/tests/test_consultation_intake.py::test_intake_uses_supervisor_profile_tool_and_ask_user -q`

  Expected: FAIL because `consultation_intake.py` does not exist.

- [ ] **Step 3: Implement the minimal coordinator**

  Use a bounded decision sequence with the existing `Supervisor` class: first return a `call_tool` decision for temporary Profile preparation, then return `ask_user` with a non-profile confirmation field. Build the user-facing classification from server extraction plus validated Profile output. Do not persist or register changes in this coordinator.

- [ ] **Step 4: Run the focused tests**

  Run: `python -m pytest backend/tests/test_consultation_intake.py -q`

  Expected: PASS, including the no-save invariant.

### Task 3: Replace the API shortcut while preserving session ownership

**Files:**
- Modify: `backend/api/chat.py`
- Modify: `backend/api/consultation_sessions.py`
- Modify: `backend/tests/test_consultation_intake.py`
- Add or modify: the smallest existing chat API regression test file that exercises `/api/chat`.

**Interfaces:**
- Consumes: `prepare_consultation_confirmation`, existing `sessions.checkout`, `prepare_turn`, `commit_turn`, and `/api/chat/approval`.
- Produces: server-owned confirmation state; confirmation requests ignore any client replacement text and resume the existing workflow using the stored original question.

- [ ] **Step 1: Write failing API/session tests**

  Assert a new consultation returns the Supervisor-backed confirmation payload without invoking the consultation workflow; assert a confirm request with a different client message still passes the stored original question to `prepare_turn`; assert no confirmation request can inject new fields or directly approve a profile.

- [ ] **Step 2: Run the tests to verify they fail**

  Run: `python -m pytest backend/tests/test_consultation_intake.py -k "api or session or confirmation" -q`

  Expected: FAIL because `chat.py` still calls the direct builder and the response does not expose the new metadata.

- [ ] **Step 3: Implement the API integration**

  Replace the direct `build_input_confirmation` branch with the coordinator. Keep confirmation state in `_Session`, bounded and server-owned. On `confirmation_action='confirm'`, save only the session-held supported candidates through `ProfileApprovalService`, then use only `session.input_confirmation['original_question']` to resume the existing workflow. Preserve normal profile-change and clarification handling.

- [ ] **Step 4: Run focused backend tests**

  Run: `python -m pytest backend/tests/test_consultation_intake.py backend/tests/test_profile_approval.py backend/tests/test_workflow_integration.py -q`

  Expected: PASS with zero failures.

### Task 4: Update the frontend confirmation contract and consent copy

**Files:**
- Modify: `frontend/src/api/chat.ts`
- Modify: `frontend/src/pages/Chat.tsx`

**Interfaces:**
- Consumes: optional `profile_candidates`, `consultation_only`, `save_consent_required` fields while preserving existing `fields` and `labels`.
- Produces: a card that clearly distinguishes profile DB/approval support from consultation-only values and sends the existing `confirmation_action='confirm'` event.

- [ ] **Step 1: Write or update the frontend contract/build check**

  Extend TypeScript types and add a visible UI assertion through the existing build/type-check command. The card must show that the confirmation action is explicit profile-save consent when candidates exist, while stating that unsupported consultation values are not saved.

- [ ] **Step 2: Run the frontend check to verify the new fields are missing**

  Run: `npm run build --prefix frontend`

  Expected: the new field usage fails until the types and rendering are added.

- [ ] **Step 3: Implement the minimal UI change**

  Render profile candidates and consultation-only rows separately; show DB field and approval support text. Keep the existing edit path and existing approval card. Do not add a second write API.

- [ ] **Step 4: Run the frontend build**

  Run: `npm run build --prefix frontend`

  Expected: PASS.

### Task 5: Full regression and end-to-end verification

**Files:**
- Modify only files required by failures discovered in Tasks 1–4.

- [ ] **Step 1: Run the focused Supervisor/API regression set**

  Run: `python -m pytest backend/agent/supervisor/testing backend/tests/test_supervisor_v31_stability.py backend/tests/test_supervisor_v32_version.py backend/tests/test_profile_approval.py backend/tests/test_workflow_integration.py backend/tests/test_consultation_intake.py -q`

- [ ] **Step 2: Run the complete backend suite**

  Run: `python -m pytest backend/tests backend/agent/supervisor/testing -q`

  Record any pre-existing failures separately from failures caused by this change; do not claim a clean suite without exit code 0.

- [ ] **Step 3: Run the complete frontend build**

  Run: `npm run build --prefix frontend`

- [ ] **Step 4: Inspect the final diff and status**

  Run: `git diff --check; git status --short; git diff --stat`

  Confirm only intended files changed, all existing user changes remain intact, and no direct DB write was introduced in intake.
