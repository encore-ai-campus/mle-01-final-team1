
from api.input_confirmation import build_input_confirmation


def build_consultation_summary(question, turn_id):
    """Build a display-only summary of current user input."""

    extracted = build_input_confirmation(
        question,
        turn_id,
        allow_savings_shorthand=False,
    )

    if not extracted:
        return []

    fields = dict(extracted.get("fields") or {})
    labels = extracted.get("labels") or {}

    rows = []

    region = " ".join(
        str(fields.pop(key, "") or "")
        for key in ("region_sido", "region_sigungu")
    ).strip()

    if region:
        rows.append({
            "field": "region",
            "label": "\uac70\uc8fc \uc9c0\uc5ed",
            "value": region,
        })

    for key, value in fields.items():
        if key not in labels:
            continue

        if type(value) not in (str, int, float):
            continue

        if isinstance(value, str) and not value.strip():
            continue

        rows.append({
            "field": key,
            "label": labels[key],
            "value": value,
        })

    order = {
        "age": 0,
        "region": 1,
        "employment_status": 2,
        "monthly_net_income_krw": 3,
        "annual_gross_income_krw": 4,
        "reported_monthly_income_krw": 5,
        "monthly_contribution_krw": 6,
        "reported_monthly_savings_capacity_krw": 6,
        "term_months": 7,
    }

    return sorted(
        rows,
        key=lambda row: order.get(row["field"], 100),
    )
