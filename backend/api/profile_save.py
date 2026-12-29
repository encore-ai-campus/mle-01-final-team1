"""Offer to save facts from the latest user turn without pausing the consultation."""
from copy import deepcopy
from agent.profile.information_normalizer import normalize_value
import re
from uuid import uuid4

from agent.consultation.clarification import actual_text
from agent.consultation.context import canonical
from agent.supervisor.tools.profile_fields import REPORTED_SAVINGS_CAPACITY, validate_profile
from api.consultation_intake import _approval_value, save_confirmed_profile_fields
from api.input_confirmation import LABELS, PROFILE_DB_FIELDS, build_input_confirmation

NET = "monthly_net_income_krw"
GROSS = "annual_gross_income_krw"
REPORTED = "reported_monthly_income_krw"
MAX_OFFERS = 8
_NOT_CURRENT = re.compile(
    r"만약|가정|시나리오|친구|배우자|가족|예를\s*들|(?:이|라|였)라?면|"
    r"일\s*경우|아니라|아닌데|말고|받고\s*싶"
)
_EMPLOYMENT = re.compile(
    r"(?:직장인|회사원|대학생|대학원생|취업준비생|프리랜서|자영업자)"
    r"\s*(?:인데|입니다|이에요|이야|이고|이고요|이거든|[.。!]|$)"
)

_SAVINGS_CAPACITY_QUESTION = re.compile(r"저축\s*(?:을\s*)?(?:할\s*수|가능)")


def _new_profile_values(question, state, previous, partial_answers, previous_partial_answers):
    values = {}
    reported = None
    if actual_text(question) and not state.get("scenario_state") and not _NOT_CURRENT.search(question):
        extracted = build_input_confirmation(
            question, "followup_profile", allow_savings_shorthand=not state.get("pending_input"),
        )
        values = {item["field"]: item["value"] for item in extracted["profile_candidates"]}
        if "employment_status" in values and not _EMPLOYMENT.search(question):
            values.pop("employment_status")
        reported = extracted["fields"].get(REPORTED)

    pending = {item["id"]: item for item in (previous or {}).get("pending_input", [])
               if item.get("status") == "pending"}
    for item in state.get("pending_input", []):
        question_id = item.get("id")
        issued = pending.get(question_id)
        if (issued is None or item.get("target") not in {"profile", "supervisor"}
                or item.get("scenario_id") is not None):
            continue
        if item.get("status") == "resolved":
            answers = item.get("answers", {})
        elif item.get("status") == "pending":
            answers = partial_answers.get(question_id, {})
        else:
            continue

        previous_values = previous_partial_answers.get(question_id, {})
        issued_question = issued.get("question") or ""
        for field, value in answers.items():
            if field in previous_values and previous_values[field] == value:
                continue
            if canonical(field) == "monthly_contribution_krw" and _SAVINGS_CAPACITY_QUESTION.search(issued_question):
                values[REPORTED_SAVINGS_CAPACITY] = value
                continue
            key = field.rsplit(".", 1)[-1]
            if key in {NET, GROSS} and reported is not None:
                continue  # A free-form amount still needs an explicit income basis.
            if key in PROFILE_DB_FIELDS and ("." not in field or field == PROFILE_DB_FIELDS[key]):
                values[key] = value

    validated = {}
    for field, value in values.items():
        normalized = _approval_value(field, value)
        if field == "region_sido":
            try:
                normalized = normalize_value(
                    "basic_profile.region_sido", normalized
                )
            except ValueError:
                continue
        domain = PROFILE_DB_FIELDS[field].split(".", 1)[0]
        try:
            validate_profile(domain, {field: normalized})
        except ValueError:
            continue
        if normalized is not None:
            validated[field] = normalized
    return validated, reported if NET not in validated and GROSS not in validated else None


def offer_profile_save(
    session, question, state, previous, read_profile, *, partial_answers=None, previous_partial_answers=None,
    saved_fields=(),
):
    values, reported = _new_profile_values(
        question, state, previous, partial_answers or {}, previous_partial_answers or {},
    )
    # Exclude only fields confirmed written in this turn, not the whole offer.
    saved_fields = set(saved_fields)
    values = {field: value for field, value in values.items()
              if PROFILE_DB_FIELDS[field] not in saved_fields}
    # An unclassified monthly income could overwrite an already saved basis.
    if saved_fields.intersection((PROFILE_DB_FIELDS[NET], PROFILE_DB_FIELDS[GROSS])):
        reported = None
    if not values and reported is None:
        return None

    fields = list(values)
    if reported is not None:
        fields.extend((NET, GROSS))
    snapshot = read_profile([PROFILE_DB_FIELDS[field] for field in fields])
    current = {}
    for field in fields:
        domain, column = PROFILE_DB_FIELDS[field].split(".", 1)
        current[field] = snapshot[domain][column]
    def comparable_value(field, value):
        if field == "region_sido" and value is not None:
            try:
                return normalize_value(
                    "basic_profile.region_sido", value
                )
            except ValueError:
                return value
        return value

    changes = [
        {"field": field, "label": LABELS[field], "value": value, "current_value": current[field]}
        for field, value in values.items()
        if comparable_value(field, value) != comparable_value(field, current[field])
    ]
    if not changes and reported is None:
        return None

    proposal = {"change_id": "profile_save_" + uuid4().hex, "fields": changes}
    if reported is not None:
        proposal.update(
            reported_monthly_income_krw=reported,
            current_monthly_net_income_krw=current[NET],
            current_annual_gross_income_krw=current[GROSS],
        )
    offers = session.profile_save_offers
    if len(offers) >= MAX_OFFERS:
        offers.pop(next(iter(offers)))
    offers[proposal["change_id"]] = {"proposal": deepcopy(proposal)}
    return proposal


def resolve_profile_save(session, user_id, change_id, action, income_basis=None, annual_gross_income=None):
    if session.owner != str(user_id):
        raise ValueError("PROFILE_SAVE_OWNER_MISMATCH")
    item = session.profile_save_offers.get(change_id)
    if item is None:
        raise ValueError("PROFILE_SAVE_NOT_FOUND")

    status = "approved" if action == "approve" else "rejected"
    selection = (status, income_basis, annual_gross_income)
    previous = item.get("resolution")
    if previous is not None:
        if previous != selection:
            raise ValueError("PROFILE_SAVE_ALREADY_RESOLVED")
        return {"change_id": change_id, "status": status}

    if action == "approve":
        proposal = item["proposal"]
        changes = list(proposal["fields"])
        reported = proposal.get("reported_monthly_income_krw")
        if reported is not None and income_basis == "net" and annual_gross_income is None:
            changes.append({"field": NET, "value": reported,
                            "current_value": proposal["current_monthly_net_income_krw"]})
        elif reported is not None and income_basis == "gross" and annual_gross_income is not None:
            changes.append({"field": GROSS, "value": annual_gross_income,
                            "current_value": proposal["current_annual_gross_income_krw"]})
        elif not ((reported is None and income_basis is None or reported is not None and income_basis == "skip")
                  and annual_gross_income is None):
            raise ValueError("PROFILE_SAVE_INCOME_BASIS_REQUIRED")
        if not changes:
            raise ValueError("PROFILE_SAVE_FIELDS_REQUIRED")

        receipt = save_confirmed_profile_fields({
            "profile_candidates": [
                {"field": change["field"], "value": change["value"],
                 "expected_value": change["current_value"], "approval_supported": True}
                for change in changes
            ],
        }, authenticated_user_id=user_id)
        if receipt.get("status") != "approved":
            raise ValueError("PROFILE_SAVE_NOT_APPROVED")

    item["resolution"] = selection
    return {"change_id": change_id, "status": status}
