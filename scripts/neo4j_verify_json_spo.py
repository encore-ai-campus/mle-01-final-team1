"""Validate Neo4j loader input JSON and check one directed triple per catalog relationship pattern."""

import argparse
from collections import Counter
import csv
from dataclasses import asdict, dataclass
from datetime import date, datetime
import json
import math
from pathlib import Path
import re
import sys


FINANCIAL_TYPES = ("deposit", "savings", "loan")
DATASETS = tuple(f"{kind}_{suffix}" for kind in FINANCIAL_TYPES for suffix in ("products", "rates")) + ("youth_policy",)
PRODUCT_KEYS = ("product_id", "disclosure_month")
PRODUCT_REQUIRED = {
    "product_id": "string", "disclosure_month": "yyyymm", "institution_id": "string",
    "product_name": "string", "product_code": "string",
}
PRODUCT_OPTIONAL = {
    "institution_name": "string", "disclosure_start_date": "date", "disclosure_end_date": "date",
    "disclosure_end_date_status": "string", "join_method": "string_array", "join_restriction_code": "string",
    "min_subscription_amount_krw": "integer", "special_condition": "string", "additional_note": "string",
    "eligible_member": "string",
}
POLICY_REQUIRED = {
    "policy_id": "string", "policy_name": "string", "support_content": "string",
}
POLICY_OPTIONAL = {
    "policy_description": "string", "region_code": "string_array", "operating_institution_id": "string",
    "operating_institution": "string", "application_period": "string", "application_period_status": "string",
    "application_period_code": "string", "business_start_date": "date", "business_end_date": "date",
    "business_period_note": "string",
    "application_start_date": "date", "application_end_date": "date", "application_method": "string",
    "min_age": "integer", "max_age": "integer", "age_limit_flag": "string", "income_condition_note": "string",
    "application_url": "string", "policy_provision_method_code": "string",
}


def iso_date(value):
    if not isinstance(value, str):
        return False
    try:
        return date.fromisoformat(value).isoformat() == value
    except ValueError:
        return False


def nonblank_string(value):
    return isinstance(value, str) and bool(value.strip())


def valid_month(value):
    return (isinstance(value, str) and re.fullmatch(r"[0-9]{4}(0[1-9]|1[0-2])", value) is not None
            and value[:4] != "0000")


FIELD_TYPES = {
    "string": nonblank_string,
    "yyyymm": valid_month,
    "date": iso_date,
    "integer": lambda value: type(value) is int,
    "positive_integer": lambda value: type(value) is int and value > 0,
    "number": lambda value: type(value) is int or (type(value) is float and math.isfinite(value)),
    "string_array": lambda value: isinstance(value, list) and all(map(nonblank_string, value)),
    "rate_basis": lambda value: isinstance(value, dict) and bool(value)
    and all(item is None or nonblank_string(item) for item in value.values()),
}


def parse_records(text):
    def strict_object(pairs):
        values = {}
        for key, value in pairs:
            if key in values:
                raise ValueError(f"Duplicate JSON key: {key}")
            values[key] = value
        return values

    def reject_constant(token):
        raise ValueError(f"Invalid JSON number: {token}")

    payload = json.loads(text, object_pairs_hook=strict_object, parse_constant=reject_constant)
    if not isinstance(payload, dict) or not isinstance(payload.get("records"), list):
        raise ValueError("Expected a JSON object with a records array")
    return payload["records"]


def dataset_contract(dataset):
    if dataset == "youth_policy":
        return ("policy_id",), POLICY_REQUIRED, POLICY_OPTIONAL, ()
    if dataset.endswith("_products"):
        return ("product_id",), PRODUCT_REQUIRED, PRODUCT_OPTIONAL, ()

    key_fields = (*PRODUCT_KEYS, "rate_type_code")
    required = {
        "product_id": "string", "disclosure_month": "yyyymm",
        "rate_type_code": "string", "rate_basis": "rate_basis",
    }
    optional = {"institution_id": "string", "product_code": "string", "rate_type": "string"}
    if dataset == "loan_rates":
        key_fields += ("repayment_type_code",)
        required.update(repayment_type_code="string", min_rate="number", max_rate="number")
        optional.update(repayment_type="string", average_rate="number", average_rate_status="string")
        return key_fields, required, optional, ("min_rate", "max_rate", "average_rate")

    key_fields += ("term_months",)
    required.update(term_months="positive_integer", base_rate="number", max_rate="number")
    if dataset == "savings_rates":
        key_fields += ("saving_type_code",)
        required["saving_type_code"] = "string"
        optional["saving_type"] = "string"
    return key_fields, required, optional, ("base_rate", "max_rate")


def inspect_records(dataset, records, *, parent_keys=None):
    key_fields, required, optional, basis_fields = dataset_contract(dataset)
    issue_types = ("missing_required", "invalid_type_or_format", "duplicate_key",
                   "unmatched_disclosure", "invalid_record")
    issues = Counter(dict.fromkeys(issue_types, 0))
    samples = []
    optional_missing = Counter()
    seen = set()

    def add_issue(issue, row, field=None):
        issues[issue] += 1
        if len(samples) < 12:
            samples.append({"issue": issue, "record_index": row, "field": field})

    for index, row in enumerate(records):
        if not isinstance(row, dict):
            add_issue("invalid_record", index)
            continue
        for field, kind in {**required, **optional}.items():
            value = row.get(field)
            if value is None or (isinstance(value, str) and not value.strip()):
                if field in required:
                    add_issue("missing_required", index, field)
                else:
                    optional_missing[field] += 1
            elif not FIELD_TYPES[kind](value) or (field == "rate_basis" and set(value) != set(basis_fields)):
                add_issue("invalid_type_or_format", index, field)

        if all(FIELD_TYPES[required[field]](row.get(field)) for field in key_fields):
            identity = tuple(row[field] for field in key_fields)
            if identity in seen:
                add_issue("duplicate_key", index)
            seen.add(identity)
        if (parent_keys is not None and nonblank_string(row.get("product_id")) and valid_month(row.get("disclosure_month"))
                and (row["product_id"], row["disclosure_month"]) not in parent_keys):
            add_issue("unmatched_disclosure", index)

    return {
        "records": len(records), "identity_fields": list(key_fields),
        "required_fields": required, "optional_fields": optional,
        "issues": dict(issues), "optional_missing": dict(sorted(optional_missing.items())),
        "issue_samples": samples, "passed": not any(issues.values()),
    }


def verify_input(data):
    checks = {}
    all_product_ids = set()
    product_id_duplicates = 0
    for kind in FINANCIAL_TYPES:
        product_name = f"{kind}_products"
        rate_name = f"{kind}_rates"
        checks[product_name] = inspect_records(product_name, data[product_name])
        parent_keys = {
            (row["product_id"], row["disclosure_month"]) for row in data[product_name]
            if isinstance(row, dict) and nonblank_string(row.get("product_id")) and valid_month(row.get("disclosure_month"))
        }
        product_ids = {identifier for identifier, _ in parent_keys}
        product_id_duplicates += len(product_ids & all_product_ids)
        all_product_ids.update(product_ids)
        checks[rate_name] = inspect_records(rate_name, data[rate_name], parent_keys=parent_keys)
    checks["youth_policy"] = inspect_records("youth_policy", data["youth_policy"])
    return {
        "datasets": checks, "records": sum(check["records"] for check in checks.values()),
        "cross_dataset_product_id_duplicates": product_id_duplicates,
        "passed": not product_id_duplicates and all(check["passed"] for check in checks.values()),
    }


@dataclass(frozen=True)
class Triple:
    subject_label: str
    subject_id: str
    predicate: str
    object_label: str
    object_id: str
    dataset: str
    source_locator: str

    @property
    def shape(self):
        return self.subject_label, self.predicate, self.object_label


def build_triples(data):
    product_id = "fss:deposit:0010001:WR0001B"
    policy_id = "20261113005400214853"
    product_index, product = next((index, row) for index, row in enumerate(data["deposit_products"])
                                  if row["product_id"] == product_id)
    rate_index, rate = next((index, row) for index, row in enumerate(data["deposit_rates"])
                            if row["product_id"] == product_id and row["disclosure_month"] == product["disclosure_month"]
                            and row["term_months"] == 12 and row["rate_type_code"] == "S")
    policy_index, policy = next((index, row) for index, row in enumerate(data["youth_policy"])
                                if row["policy_id"] == policy_id)
    disclosure_id = f'{product_id}:{product["disclosure_month"]}'
    rate_id = f'{disclosure_id}:{rate["rate_type_code"]}:{rate["term_months"]}'
    benefit_id = f"{policy_id}:001"
    deposit = f"/records/{product_index}"
    option = f"/records/{rate_index}"
    youth = f"/records/{policy_index}"
    return [
        Triple("FinancialProduct", product_id, "OFFERED_BY", "Institution", product["institution_id"],
               "deposit_products", f"{deposit}/institution_id"),
        Triple("FinancialProduct", product_id, "HAS_PRODUCT_TYPE", "ProductType", "deposit",
               "deposit_products", f"{deposit}/product_id"),
        Triple("FinancialProduct", product_id, "HAS_DISCLOSURE", "ProductDisclosure", disclosure_id,
               "deposit_products", f"{deposit}/disclosure_month"),
        Triple("ProductDisclosure", disclosure_id, "HAS_RATE_OPTION", "RateOption", rate_id,
               "deposit_rates", f"{option}/term_months"),
        Triple("FinancialProduct", product_id, "SUPPORTED_BY", "Evidence",
               f"deposit|{product_id}|join_method|processed", "deposit_products", f"{deposit}/join_method"),
        Triple("RateOption", rate_id, "SUPPORTED_BY", "Evidence",
               f"deposit|{rate_id}|base_rate|processed", "deposit_rates", f"{option}/base_rate"),
        Triple("YouthPolicy", policy_id, "HAS_BENEFIT", "Benefit", benefit_id,
               "youth_policy", f"{youth}/support_content"),
        Triple("YouthPolicy", policy_id, "APPLIES_TO", "Region", policy["region_code"][0],
               "youth_policy", f"{youth}/region_code/0"),
        Triple("YouthPolicy", policy_id, "OPERATED_BY", "Institution", policy["operating_institution_id"],
               "youth_policy", f"{youth}/operating_institution_id"),
        Triple("YouthPolicy", policy_id, "SUPPORTED_BY", "Evidence",
               f"youth_policy|{policy_id}|min_age|processed", "youth_policy", f"{youth}/min_age"),
        Triple("Benefit", benefit_id, "SUPPORTED_BY", "Evidence",
               f"youth_policy|{policy_id}|description|processed", "youth_policy", f"{youth}/support_content"),
    ]


def verify_triples(query, triples, identity_fields, declared_shapes):
    examples = []
    for triple in triples:
        subject_key = identity_fields[triple.subject_label]
        object_key = identity_fields[triple.object_label]
        statement = (
            f"MATCH (s:{triple.subject_label} {{{subject_key}: $subject_id}})"
            f"-[r:{triple.predicate}]->(o:{triple.object_label} {{{object_key}: $object_id}})"
        )
        parameters = {"subject_id": triple.subject_id, "object_id": triple.object_id}
        if triple.object_label == "Evidence":
            statement += "\nWHERE o.source_file = $source_file AND o.source_locator = $source_locator"
            parameters.update(source_file=f"data/processed/{triple.dataset}.json", source_locator=triple.source_locator)
        [[matches]], _ = query(statement + "\nRETURN count(r)", parameters)
        examples.append({
            **asdict(triple), "matches": matches, "declared_in_ontology": triple.shape in declared_shapes,
            "passed": matches == 1,
        })
    return {
        "expected_examples": len(examples),
        "matched_examples": sum(example["passed"] for example in examples),
        "examples": examples,
        "passed": bool(examples) and all(example["passed"] for example in examples),
    }


def main():
    from neo4j_ingest import KEYS, QueryAPI
    from neo4j_verify_full import CATALOG_RELATIONSHIPS

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, required=True)
    parser.add_argument("--ontology", type=Path, required=True)
    parser.add_argument("--credentials", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    report = {"checked_at": datetime.now().astimezone().isoformat(), "status": "FAIL"}
    try:
        data = {name: parse_records((args.data_dir / f"{name}.json").read_text(encoding="utf-8-sig"))
                for name in DATASETS}
        report["input_json"] = verify_input(data)
        if report["input_json"]["passed"]:
            with args.ontology.open(encoding="utf-8-sig", newline="") as file:
                declared = {(row["from_entity"], row["relation"], row["to_entity"]) for row in csv.DictReader(file)}
            triples = build_triples(data)
            if {triple.shape for triple in triples} != CATALOG_RELATIONSHIPS:
                raise ValueError("Representative triples no longer cover all catalog relationship patterns")
            api = QueryAPI(args.credentials, read_only=True)
            report["spo"] = verify_triples(api.query, triples, KEYS, declared)
            missing = sorted(CATALOG_RELATIONSHIPS - declared)
            report["ontology_alignment"] = {
                "catalog_patterns": len(CATALOG_RELATIONSHIPS),
                "declared_patterns": len(CATALOG_RELATIONSHIPS & declared),
                "missing_patterns": missing, "passed": not missing,
            }
            if report["spo"]["passed"]:
                report["status"] = "DOCUMENTATION_GAP" if missing else "PASS"
    except Exception as error:
        report["error_type"] = type(error).__name__
        print(f"Input JSON and S-P-O verification failed: {error}", file=sys.stderr)
    args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
                           encoding="utf-8")
    print("status", report["status"])
    return {"PASS": 0, "FAIL": 1, "DOCUMENTATION_GAP": 2}[report["status"]]


if __name__ == "__main__":
    raise SystemExit(main())
