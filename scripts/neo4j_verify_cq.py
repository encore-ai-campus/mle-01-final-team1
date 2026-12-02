"""Compare 11 Neo4j competency questions and their Evidence against processed JSON."""

import argparse
from collections import Counter
from dataclasses import dataclass
from datetime import datetime
import json
from pathlib import Path
import sys


DATASETS = (
    "deposit_products", "savings_products", "loan_products",
    "deposit_rates", "savings_rates", "loan_rates", "youth_policy",
)
MONTH = "202610"
DEPOSIT = "fss:deposit:0010001:WR0001B"
SAVING = "fss:saving:0010001:WR0001F"
LOAN = "fss:rent:020000:202610:0010001:10561"
COUNSELING_POLICY = "20261006005400213910"
CAREGIVER_POLICY = "20261113005400214853"
WOORI_BANK = "0010001"
SOURCE_ALIASES = {"description": "support_content", "delivery_method": "policy_provision_method_code"}

RATE_PATH = """
MATCH (p:FinancialProduct {product_id: $product_id})
    -[:HAS_DISCLOSURE]->(:ProductDisclosure {disclosure_month: $month})
    -[:HAS_RATE_OPTION]->(owner:RateOption {rate_type_code: $rate_type_code})
WHERE $term_months IS NULL OR owner.term_months = $term_months
"""
PRODUCT_PATH = "MATCH (owner:FinancialProduct {product_id: $product_id})"
POLICY_PATH = "MATCH (owner:YouthPolicy {policy_id: $policy_id})"
BENEFIT_PATH = """
MATCH (:YouthPolicy {policy_id: $policy_id})-[:HAS_BENEFIT]->(owner:Benefit)
"""
INSTITUTION_QUERY = """
MATCH (:Institution {institution_id: $institution_id})
    <-[:OFFERED_BY]-(p:FinancialProduct)-[:HAS_PRODUCT_TYPE]->(t:ProductType)
WITH t.product_type_code AS product_type, count(DISTINCT p) AS products
RETURN {product_type: product_type, products: products}, []
"""
SAVING_PATH = """
MATCH (p:FinancialProduct)-[:HAS_PRODUCT_TYPE]->(:ProductType {product_type_code: 'savings'})
MATCH (p)-[:HAS_DISCLOSURE]->(:ProductDisclosure {disclosure_month: $month})
    -[:HAS_RATE_OPTION]->(owner:RateOption {term_months: $term_months})
WHERE owner.base_rate IS NOT NULL
"""
PROFILE_PATHS_QUERY = """
CALL () {
    MATCH (:User)-[:HAS_BASIC_PROFILE]->(:BasicProfile)
    RETURN count(*) AS basic_profile_paths
}
CALL () {
    MATCH (u:User)-[:HAS_BASIC_PROFILE]->(:BasicProfile)-[:HAS_GOAL]->(:Goal)
    MATCH (u)-[:HAS_FINANCIAL_PROFILE]->(:FinancialProfile)
    RETURN count(DISTINCT u) AS users_with_goal_and_profiles
}
RETURN basic_profile_paths, users_with_goal_and_profiles
"""


@dataclass(frozen=True)
class Scenario:
    id: str
    description: str
    statement: str
    parameters: dict
    expected: list
    limitation: str = ""


def select(data, dataset, **filters):
    return [(dataset, index, row) for index, row in enumerate(data[dataset])
            if all(row.get(field) == value for field, value in filters.items())]


def catalog_case(cq_id, description, path, parameters, records, fields, evidence_fields, *, limitation=""):
    if not records:
        raise ValueError(f"{cq_id}: no matching source rows")
    expressions = {}
    for field in fields:
        expression = "p.product_id" if field == "product_id" else f"owner.{field}"
        expressions[field] = f"toString({expression})" if field.endswith("_date") else expression
    projection = ", ".join(f"{field}: {expression}" for field, expression in expressions.items())
    statement = path + f"\nRETURN {{{projection}}}, " + """
        [(owner)-[:SUPPORTED_BY]->(e:Evidence) WHERE e.supports_property IN $evidence_fields |
         e { .source_file, .source_locator, .source_field, .supports_property, .source_value }]
    """
    expected = []
    for dataset, index, source in records:
        answer = {field: source.get(SOURCE_ALIASES.get(field, field)) for field in fields}
        evidence = []
        for field in evidence_fields:
            source_field = SOURCE_ALIASES.get(field, field)
            value = source.get(source_field)
            if value is not None:
                evidence.append({
                    "source_file": f"data/processed/{dataset}.json",
                    "source_locator": f"/records/{index}/{source_field}",
                    "source_field": source_field, "supports_property": field, "source_value": value,
                })
        expected.append([answer, evidence])
    return Scenario(cq_id, description, statement, {**parameters, "evidence_fields": evidence_fields},
                    expected, limitation)


def build_scenarios(data):
    def rate(cq_id, title, dataset, product_id, rate_type, term, fields, evidence_fields):
        filters = {"product_id": product_id, "disclosure_month": MONTH, "rate_type_code": rate_type}
        selected = select(data, dataset, **(filters if term is None else {**filters, "term_months": term}))
        parameters = {"product_id": product_id, "month": MONTH, "rate_type_code": rate_type, "term_months": term}
        return catalog_case(cq_id, title, RATE_PATH, parameters, selected, fields, evidence_fields)

    deposit = select(data, "deposit_products", product_id=DEPOSIT)
    saving = select(data, "savings_products", product_id=SAVING)
    counseling = select(data, "youth_policy", policy_id=COUNSELING_POLICY)
    caregiver = select(data, "youth_policy", policy_id=CAREGIVER_POLICY)
    bank_types = []
    for dataset, product_type in (("deposit_products", "deposit"), ("savings_products", "savings"),
                                  ("loan_products", "loan")):
        product_ids = {row["product_id"] for _, _, row in select(data, dataset, institution_id=WOORI_BANK)}
        if product_ids:
            bank_types.append([{"product_type": product_type, "products": len(product_ids)}, []])
    if not bank_types:
        raise ValueError("CQ-06: no matching source rows")
    saving_24 = [record for record in select(data, "savings_rates", disclosure_month=MONTH, term_months=24)
                 if record[2].get("base_rate") is not None]
    deadline = ("application_start_date", "application_end_date", "application_method")
    return [
        rate("CQ-01", "WON플러스예금 12개월 단리 기본금리", "deposit_rates", DEPOSIT, "S", 12,
             ("base_rate",), ("base_rate",)),
        rate("CQ-02", "우리SUPER주거래적금 12개월 단리 기본·최고금리", "savings_rates", SAVING, "S", 12,
             ("saving_type_code", "base_rate", "max_rate"), ("base_rate", "max_rate")),
        rate("CQ-03", "우리전세론 변동금리 범위와 상환 방식별 평균금리", "loan_rates", LOAN, "C", None,
             ("repayment_type_code", "min_rate", "max_rate", "average_rate", "average_rate_status"),
             ("min_rate", "max_rate", "average_rate")),
        catalog_case("CQ-04", "청년 우울증 치료비 접수기간과 마감 시각", POLICY_PATH,
                     {"policy_id": COUNSELING_POLICY}, counseling, deadline, deadline),
        catalog_case("CQ-05", "자기돌봄비 지원 자격에 필요한 연령 조건", POLICY_PATH,
                     {"policy_id": CAREGIVER_POLICY}, caregiver, ("min_age", "max_age"), ("min_age", "max_age"),
                     limitation="정책의 연령 근거를 확인함. 사용자별 연령·소득·지역 등 자격 비교는 미검증."),
        Scenario("CQ-06", "우리은행 상품 유형", INSTITUTION_QUERY, {"institution_id": WOORI_BANK}, bank_types),
        catalog_case("CQ-07", "WON플러스예금 가입 채널", PRODUCT_PATH,
                     {"product_id": DEPOSIT}, deposit, ("join_method",), ("join_method",)),
        catalog_case("CQ-08", "우리SUPER주거래적금 급여·연금 이체 우대조건", PRODUCT_PATH,
                     {"product_id": SAVING}, saving, ("special_condition",), ("special_condition",)),
        catalog_case("CQ-09", "가족돌봄청년 자기돌봄비 지원 금액과 방식", BENEFIT_PATH,
                     {"policy_id": CAREGIVER_POLICY}, caregiver, ("description", "delivery_method"),
                     ("description", "delivery_method")),
        catalog_case("CQ-10", "WON플러스예금 최소 가입금액", PRODUCT_PATH,
                     {"product_id": DEPOSIT}, deposit, ("min_subscription_amount_krw",),
                     ("min_subscription_amount_krw",)),
        catalog_case("CQ-11", "2년 저축 목표에 비교할 수 있는 24개월 적금 후보", SAVING_PATH,
                     {"month": MONTH, "term_months": 24}, saving_24,
                     ("product_id", "rate_type_code", "saving_type_code", "base_rate"), ("base_rate",),
                     limitation="24개월 금리 후보·근거를 확인함. 월 100만 원과 가입 조건을 적용한 추천은 미검증."),
    ]


def normalize_numbers(value):
    # Neo4j may return an integral JSON rate as a floating-point property.
    if isinstance(value, float) and value.is_integer():
        return int(value)
    if isinstance(value, dict):
        return {key: normalize_numbers(item) for key, item in value.items()}
    if isinstance(value, list):
        return [normalize_numbers(item) for item in value]
    return value


def json_key(value):
    return json.dumps(normalize_numbers(value), ensure_ascii=False, sort_keys=True)


def normalize_evidence(item):
    value = item.get("source_value")
    if item.get("supports_property") == "join_method" and isinstance(value, str):
        try:
            return {**item, "source_value": json.loads(value)}
        except json.JSONDecodeError:
            return item
    return item


def assess(expected, actual):
    expected = sorted(expected, key=lambda row: json_key(row[0]))
    actual = sorted(actual, key=lambda row: json_key(row[0]))
    answers_match = [json_key(answer) for answer, _ in expected] == [json_key(answer) for answer, _ in actual]
    required_keys = Counter((json_key(answer), json_key(item)) for answer, items in expected for item in items)
    returned_keys = Counter(
        (json_key(answer), json_key(normalize_evidence(item))) for answer, items in actual for item in items
    )
    matched = (required_keys & returned_keys).total()
    problem_samples = []
    for difference, items in (("missing", required_keys - returned_keys), ("unexpected", returned_keys - required_keys)):
        for (answer, evidence), count in items.most_common(3):
            problem_samples.append({
                "difference": difference, "answer": json.loads(answer), "evidence": json.loads(evidence), "count": count,
            })
    return {
        "answers_match": answers_match,
        "expected_row_count": len(expected),
        "observed_row_count": len(actual),
        "expected_sample": expected[:3],
        "observed_sample": actual[:3],
        "evidence": {
            "expected": required_keys.total(), "observed": returned_keys.total(), "matched": matched,
            "passed": answers_match and required_keys == returned_keys,
            "problem_samples": problem_samples,
        },
    }


def verify(api, data, report):
    scenarios = build_scenarios(data)
    profile_rows, _ = api.query(PROFILE_PATHS_QUERY)
    [(basic_profiles, goal_profiles)] = profile_rows
    results = report["cases"]
    for case in scenarios:
        actual, _ = api.query(case.statement, case.parameters)
        outcome = assess(case.expected, actual)
        catalog_matches = outcome["answers_match"] and outcome["evidence"]["passed"]
        result = {
            "description": case.description,
            "status": ("PARTIAL" if case.limitation else "PASS") if catalog_matches else "FAIL",
            "limitation": case.limitation or None,
            **outcome,
        }
        if case.id == "CQ-05":
            result["observed_basic_profile_paths"] = basic_profiles
        if case.id == "CQ-11":
            result["observed_users_with_goal_and_profiles"] = goal_profiles
            result["expected_distinct_products"] = len({row[0]["product_id"] for row in case.expected})
            result["observed_distinct_products"] = len({row[0]["product_id"] for row in actual})
        results[case.id] = result
    complete_evidence = [row["evidence"] for row in results.values()
                         if not row["limitation"] and row["evidence"]["expected"]]
    partial_evidence = [row["evidence"] for row in results.values()
                        if row["limitation"] and row["evidence"]["expected"]]
    report["summary"] = {
        "scenario_counts": {status: sum(row["status"] == status for row in results.values())
                            for status in ("PASS", "PARTIAL", "FAIL")},
        "complete_answers_with_evidence": {
            "matched": sum(row["passed"] for row in complete_evidence), "expected": len(complete_evidence),
        },
        "partial_catalog_results_with_evidence": {
            "matched": sum(row["passed"] for row in partial_evidence), "expected": len(partial_evidence),
        },
        "evidence_fields": {metric: sum(row["evidence"][metric] for row in results.values())
                            for metric in ("matched", "expected", "observed")},
    }
    report["passed"] = all(row["status"] != "FAIL" for row in results.values())


def main():
    from neo4j_ingest import QueryAPI, read_rows

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, required=True)
    parser.add_argument("--credentials", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    report = {"checked_at": datetime.now().astimezone().isoformat(), "passed": False, "cases": {}}
    try:
        data = {dataset: read_rows(args.data_dir, dataset) for dataset in DATASETS}
        verify(QueryAPI(args.credentials, read_only=True), data, report)
    except Exception as exc:
        report["error_type"] = type(exc).__name__
        print(f"CQ verification failed: {exc}", file=sys.stderr)
    args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
                           encoding="utf-8")
    print("passed", report["passed"])
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
