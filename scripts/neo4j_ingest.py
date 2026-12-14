"""Load the validated sample or all processed catalog data into Neo4j."""

import argparse
import base64
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date
import errno
from http.client import IncompleteRead
import json
import os
from pathlib import Path
import re
import socket
import subprocess
import sys
import time
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlsplit
from urllib.request import Request, urlopen


HERE = Path(__file__).resolve().parent
TEMPLATE = HERE / "neo4j_sample_30_load.cypher"
TYPES = {"deposit": "정기예금", "savings": "적금", "loan": "전세자금대출"}
PRODUCT_EVIDENCE = (
    "join_method", "special_condition", "min_subscription_amount_krw", "additional_note", "eligible_member",
)
RATE_EVIDENCE = ("base_rate", "min_rate", "max_rate", "average_rate")
POLICY_EVIDENCE = (
    "application_period", "application_start_date", "application_end_date",
    "application_period_code", "business_start_date", "business_end_date", "business_period_note",
    "application_method", "min_age", "max_age", "income_condition_note", "application_url",
)
POLICY_METADATA = ("updated_at", "reference_url_1", "reference_url_2")
DISCLOSURE_FIELDS = (
    "product_id", "disclosure_month", "disclosure_start_date", "disclosure_end_date", "disclosure_end_date_status",
)
RATE_FIELDS = (
    "rate_type_code", "rate_type", "saving_type_code", "saving_type", "repayment_type_code",
    "repayment_type", "term_months", "average_rate_status", *RATE_EVIDENCE,
)
KEYS = {
    "FinancialProduct": "product_id", "ProductDisclosure": "disclosure_id", "RateOption": "rate_option_id",
    "ProductType": "product_type_code", "Institution": "institution_id", "YouthPolicy": "policy_id",
    "Benefit": "benefit_id", "Region": "region_code", "Evidence": "evidence_id",
}


@dataclass
class ImportData:
    institutions: list
    products: list
    policies: list
    nodes: dict
    relationships: dict
    name_conflicts: list


def read_rows(folder, name):
    return json.loads((folder / f"{name}.json").read_text(encoding="utf-8-sig"))["records"]


def props(row, fields):
    return {key: row[key] for key in fields if row.get(key) is not None}


def require_id(value, label):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"Missing or invalid {label}")
    return value


def verify_dates(values, *keys):
    for key in keys:
        if key in values:
            date.fromisoformat(values[key])


def prepare(folder, sample):
    template = TEMPLATE.read_text(encoding="utf-8")
    selected = set(re.findall(r'\{id: "([^"]+)", idx: \d+', template)) if sample else None
    if sample and len(selected) != 30:
        raise ValueError("Expected the 30 existing sample IDs")

    products, policies = [], []
    rates_seen, product_ids, policy_ids, region_codes = set(), set(), set(), set()
    institution_types, institution_names = {}, defaultdict(set)
    relationships = Counter()
    kinds_loaded = set()

    def remember_institution(identifier, name, kind):
        require_id(identifier, "institution_id")
        if institution_types.setdefault(identifier, kind) != kind:
            raise ValueError(f"Institution code belongs to two domains: {identifier}")
        if name:
            institution_names[identifier].add(name)

    for kind, type_name in TYPES.items():
        rates = defaultdict(list)
        for idx, row in enumerate(read_rows(folder, f"{kind}_rates")):
            product_id = require_id(row["product_id"], "rate product_id")
            if selected is not None and product_id not in selected:
                continue
            disclosure_id = f'{product_id}:{row["disclosure_month"]}'
            code = require_id(row["rate_type_code"], "rate_type_code")
            if kind == "loan":
                suffix = f'{code}:{require_id(row["repayment_type_code"], "repayment_type_code")}'
            else:
                term = row["term_months"]
                if type(term) is not int or term <= 0:
                    raise ValueError(f"Invalid rate term for {product_id}")
                suffix = f"{code}:{term}"
                if kind == "savings":
                    suffix += f':{require_id(row["saving_type_code"], "saving_type_code")}'
            rate_id = f"{disclosure_id}:{suffix}"
            if rate_id in rates_seen:
                raise ValueError(f"Duplicate rate option ID: {rate_id}")
            rates_seen.add(rate_id)
            values = props(row, RATE_FIELDS)
            values.update({key + "_basis": value for key, value in row["rate_basis"].items() if value is not None})
            relationships["SUPPORTED_BY"] += len(props(row, RATE_EVIDENCE))
            rates[disclosure_id].append({"rate_id": rate_id, "idx": idx, "props": values})

        for idx, row in enumerate(read_rows(folder, f"{kind}_products")):
            product_id = require_id(row["product_id"], "product_id")
            if selected is not None and product_id not in selected:
                continue
            if product_id in product_ids:
                raise ValueError(f"Duplicate product ID: {product_id}")
            product_ids.add(product_id)
            month = row["disclosure_month"]
            if not re.fullmatch(r"\d{6}", month):
                raise ValueError(f"Invalid disclosure month: {product_id}")
            disclosure_id = f"{product_id}:{month}"
            disclosure = props(row, DISCLOSURE_FIELDS)
            verify_dates(disclosure, "disclosure_start_date", "disclosure_end_date")
            values = props(row, ("product_name", "product_code", "join_restriction_code", *PRODUCT_EVIDENCE))
            channels = values.get("join_method")
            if channels is not None and (
                not isinstance(channels, list) or not all(isinstance(channel, str) for channel in channels)
            ):
                raise ValueError(f"Invalid join_method for {product_id}")
            institution_id = row["institution_id"]
            remember_institution(institution_id, row.get("institution_name"), "financial")
            products.append({
                "id": product_id, "idx": idx, "dataset": kind, "institution_id": institution_id,
                "disclosure_id": disclosure_id, "product_type_name": type_name,
                "props": values, "join_method_json": json.dumps(channels, ensure_ascii=False, separators=(",", ":")),
                "disclosure": disclosure, "rates": rates.pop(disclosure_id, []),
            })
            kinds_loaded.add(kind)
            relationships["SUPPORTED_BY"] += len(props(row, PRODUCT_EVIDENCE))
        if rates:
            raise ValueError(f"Rate options without matching disclosures: {kind}, {len(rates)}")

    for idx, row in enumerate(read_rows(folder, "youth_policy")):
        policy_id = require_id(row["policy_id"], "policy_id")
        if selected is not None and policy_id not in selected:
            continue
        if policy_id in policy_ids:
            raise ValueError(f"Duplicate policy ID: {policy_id}")
        policy_ids.add(policy_id)
        values = props(row, ("policy_name", "policy_description", "application_period_status", "age_limit_flag",
                             *POLICY_EVIDENCE, *POLICY_METADATA))
        verify_dates(values, "application_start_date", "application_end_date", "business_start_date", "business_end_date")
        codes = list(dict.fromkeys(require_id(code, "region_code") for code in row.get("region_code") or []))
        region_codes.update(codes)
        relationships["APPLIES_TO"] += len(codes)
        institution_id = row.get("operating_institution_id") or None
        if institution_id is not None:
            remember_institution(institution_id, row.get("operating_institution"), "policy_operator")
            relationships["OPERATED_BY"] += 1
        if not row.get("support_content"):
            raise ValueError(f"Missing support_content for {policy_id}")
        benefit = {"benefit_index": 1, "description": row["support_content"], "delivery_method": row.get("policy_provision_method_code")}
        policies.append({
            "id": policy_id, "idx": idx, "institution_id": institution_id, "regions": codes,
            "props": values, "benefit_id": f"{policy_id}:001", "benefit": benefit,
        })
        relationships["SUPPORTED_BY"] += len(props(row, POLICY_EVIDENCE)) + len(props(benefit, ("description", "delivery_method")))

    if selected is not None and product_ids | policy_ids != selected:
        raise ValueError("The processed inputs are missing one or more existing sample IDs")

    institutions = [
        {"institution_id": identifier, "institution_type": kind,
         "institution_name": next(iter(institution_names[identifier])) if len(institution_names[identifier]) == 1 else None}
        for identifier, kind in institution_types.items()
    ]
    nodes = {
        "FinancialProduct": len(products), "ProductDisclosure": len(products), "RateOption": len(rates_seen),
        "ProductType": len(kinds_loaded), "Institution": len(institutions), "YouthPolicy": len(policies),
        "Benefit": len(policies), "Region": len(region_codes), "Evidence": relationships["SUPPORTED_BY"],
    }
    relationships.update({
        "HAS_DISCLOSURE": len(products), "HAS_PRODUCT_TYPE": len(products), "OFFERED_BY": len(products),
        "HAS_RATE_OPTION": len(rates_seen), "HAS_BENEFIT": len(policies),
    })
    conflicts = sorted(identifier for identifier, names in institution_names.items() if len(names) > 1)
    return ImportData(institutions, products, policies, nodes, dict(relationships), conflicts)


def load_queries():
    template = TEMPLATE.read_text(encoding="utf-8")
    # Keep the verified Cypher bodies. Only substitute the three literal input tables.
    bodies = re.findall(r"^CALL \(\) \{\n  UNWIND \[\n.*?^  \] AS row\n(.*?)^\}\n", template, re.M | re.S)
    if len(bodies) != 3:
        raise ValueError("Unexpected sample Cypher layout")
    return ["UNWIND $rows AS row\n" + body for body in bodies]


DEFAULT_MAX_RETRIES = 3
RETRYABLE_HTTP = {408, 429, 500, 502, 503, 504}
RETRYABLE_CURL = {7, 18, 28, 52, 55, 56}
RETRYABLE_ERRNOS = {errno.ECONNABORTED, errno.ECONNREFUSED, errno.ECONNRESET,
                    errno.EHOSTUNREACH, errno.ENETUNREACH, errno.EPIPE, errno.ETIMEDOUT}


class QueryError(RuntimeError):
    def __init__(self, message, *, retryable=False):
        super().__init__(message)
        self.retryable = retryable


def http_error(status):
    return QueryError(f"Neo4j Query API returned HTTP {status}", retryable=status in RETRYABLE_HTTP)


def send_windows_curl(endpoint, headers, body):
    # Use Windows' native trust store through Schannel and keep credentials on stdin.
    def escape(value):
        return json.dumps(value, ensure_ascii=False)

    config = [
        f"url = {escape(endpoint)}",
        *(f"header = {escape(key + ': ' + value)}" for key, value in headers.items()),
        f"data-binary = {escape(body)}",
    ]
    try:
        result = subprocess.run(
            ["curl.exe", "--silent", "--show-error", "--fail-with-body", "--max-time", "90",
             "--write-out", r"\n%{http_code}", "--config", "-"],
            input="\n".join(config).encode("utf-8"),
            capture_output=True,
            timeout=95,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except subprocess.TimeoutExpired:
        raise QueryError("Neo4j curl request timed out", retryable=True) from None
    response, _, status = result.stdout.rpartition(b"\n")
    if result.returncode == 22 and status.isdigit():
        raise http_error(int(status))
    if result.returncode:
        raise QueryError(f"Neo4j curl request failed (exit {result.returncode})",
                         retryable=result.returncode in RETRYABLE_CURL)
    return json.loads(response)


class QueryAPI:
    def __init__(self, file, *, read_only=False):
        settings = dict(os.environ)
        if file is not None:
            for line in file.read_text(encoding="utf-8-sig").splitlines():
                key, sep, value = line.partition("=")
                if sep and key.strip() in {"NEO4J_URI", "NEO4J_USERNAME", "NEO4J_PASSWORD", "NEO4J_DATABASE"}:
                    settings[key.strip()] = value.strip().strip('"\'')
        uri = urlsplit(settings["NEO4J_URI"])
        db = settings.get("NEO4J_DATABASE") or "neo4j"
        if not uri.hostname or uri.username or uri.password or uri.path not in {"", "/"} or uri.query or uri.fragment:
            raise ValueError("Unexpected Neo4j URI format")
        self.headers = {"Content-Type": "application/json", "Accept": "application/json"}
        if uri.scheme == "neo4j+s" and uri.hostname.endswith(".databases.neo4j.io") and uri.port is None:
            secret = f'{settings["NEO4J_USERNAME"]}:{settings["NEO4J_PASSWORD"]}'
            self.headers["Authorization"] = "Basic " + base64.b64encode(secret.encode()).decode("ascii")
            self.endpoint = f"https://{uri.hostname}/db/{quote(db, safe='')}/query/v2"
        elif uri.scheme == "http" and uri.hostname in {"localhost", "127.0.0.1"} and uri.port:
            self.endpoint = f"http://{uri.hostname}:{uri.port}/db/{quote(db, safe='')}/query/v2"
        else:
            raise ValueError("Use a Neo4j Aura URI or a loopback HTTP endpoint for local verification")
        self.target = f"{uri.hostname}/{db}"
        self.read_only = read_only
        self.bookmarks = []

    def query(self, statement, parameters=None):
        payload = {"statement": statement, "parameters": parameters or {}, "includeCounters": True}
        if self.read_only:
            payload["accessMode"] = "Read"
        if self.bookmarks:
            payload["bookmarks"] = self.bookmarks
        body = json.dumps(payload, ensure_ascii=False, allow_nan=False)
        try:
            result = self.send(body)
        except (json.JSONDecodeError, UnicodeDecodeError):
            raise QueryError("Neo4j Query API returned invalid JSON") from None
        if not isinstance(result, dict):
            raise QueryError("Neo4j Query API returned an invalid response")
        if result.get("errors"):
            errors = result["errors"]
            codes = [str(error.get("code") or "unknown") for error in errors]
            # Keep retry diagnostics to server codes so they don't echo input rows.
            raise QueryError(", ".join(codes),
                             retryable=all(code.startswith("Neo.TransientError.") for code in codes))
        counters = result.get("counters", {})
        if self.read_only and (
            result.get("queryType") not in (None, "r")
            or counters.get("containsUpdates") or counters.get("containsSystemUpdates")
        ):
            raise RuntimeError("A read-only request reported database changes")
        self.bookmarks = result.get("bookmarks", self.bookmarks)
        return result.get("data", {}).get("values", []), counters

    def send(self, body):
        if os.name == "nt" and self.endpoint.startswith("https:"):
            return send_windows_curl(self.endpoint, self.headers, body)
        request = Request(self.endpoint, data=body.encode("utf-8"), headers=self.headers)
        try:
            with urlopen(request, timeout=90) as response:
                return json.load(response)
        except HTTPError as exc:
            raise http_error(exc.code) from None
        except URLError as exc:
            reason = exc.reason
            retryable = isinstance(reason, (TimeoutError, ConnectionError)) or (
                isinstance(reason, OSError) and reason.errno in RETRYABLE_ERRNOS | {socket.EAI_AGAIN}
            )
            raise QueryError(f"Cannot connect to {self.target}: {type(reason).__name__}",
                             retryable=retryable) from None
        except (TimeoutError, ConnectionError, IncompleteRead) as exc:
            raise QueryError(f"Neo4j request interrupted: {type(exc).__name__}", retryable=True) from None


def query_with_retry(api, statement, parameters=None, *, max_retries, label):
    """Retry only calls the ingestion script knows are safe to replay."""
    for attempt in range(1, max_retries + 2):
        try:
            return api.query(statement, parameters) if parameters is not None else api.query(statement)
        except QueryError as exc:
            if not exc.retryable or attempt > max_retries:
                raise RuntimeError(f"{label} failed after {attempt} attempts: {exc}") from exc
            delay = min(2 ** (attempt - 1), 8)
            print(f"{label}: {exc}; retry {attempt}/{max_retries} in {delay}s",
                  file=sys.stderr, flush=True)
            time.sleep(delay)


def graph_counts(api, *, max_retries=0):
    values, _ = query_with_retry(api, """
        CALL () { MATCH (n) UNWIND labels(n) AS k WITH k, count(*) AS c RETURN collect([k, c]) AS nodes }
        CALL () { MATCH ()-[r]->() WITH type(r) AS k, count(*) AS c RETURN collect([k, c]) AS relationships }
        RETURN nodes, relationships
    """, max_retries=max_retries, label="Graph count verification")
    return dict(values[0][0]), dict(values[0][1])


def run(api, data, batch_size, *, max_retries=DEFAULT_MAX_RETRIES):
    schema, _ = query_with_retry(
        api, "SHOW CONSTRAINTS YIELD type, labelsOrTypes, properties RETURN type, labelsOrTypes, properties",
        max_retries=max_retries, label="Uniqueness constraint check",
    )
    unique = {
        (labels[0], props_[0]) for kind, labels, props_ in schema
        if kind in {"UNIQUENESS", "NODE_PROPERTY_UNIQUENESS"} and len(labels) == len(props_) == 1
    }
    missing = set(KEYS.items()) - unique
    if missing:
        raise RuntimeError(f"Missing required uniqueness constraints: {sorted(missing)}")

    totals = Counter()
    groups = (data.institutions, data.products, data.policies)
    for kind, rows, query in zip(("institutions", "products", "policies"), groups, load_queries(), strict=True):
        for offset in range(0, len(rows), batch_size):
            batch = rows[offset:offset + batch_size]
            label = f"{kind} rows {offset + 1}-{offset + len(batch)} of {len(rows)}"
            # Each query MERGEs by stable identity. If commit succeeded but the
            # response was lost, a replay matches the existing nodes and edges.
            values, counters = query_with_retry(
                api, query, {"rows": batch}, max_retries=max_retries, label=label,
            )
            if len(values) != 1 or not values[0] or values[0][0] != len(batch):
                raise RuntimeError(f"Incomplete {label}: expected {len(batch)} processed rows")
            totals.update({key: counters.get(key, 0) for key in ("nodesCreated", "relationshipsCreated")})
            if offset + len(batch) == len(rows) or (offset // batch_size + 1) % 10 == 0:
                print(f"{kind}: {offset + len(batch)}/{len(rows)}", flush=True)
    return totals


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, required=True)
    parser.add_argument("--credentials", type=Path)
    parser.add_argument("--sample", action="store_true", help="Use the existing sample IDs")
    parser.add_argument("--batch-size", type=int, default=60)
    parser.add_argument("--max-retries", type=int, default=DEFAULT_MAX_RETRIES,
                        help="Retries per request for temporary errors (0-10, default: 3)")
    parser.add_argument("--mode", choices=("dry-run", "probe", "load", "verify"), default="dry-run")
    args = parser.parse_args()
    if args.batch_size < 1:
        parser.error("--batch-size must be positive")
    if not 0 <= args.max_retries <= 10:
        parser.error("--max-retries must be between 0 and 10")
    data = prepare(args.data_dir, args.sample)
    print(json.dumps({
        "expected_nodes": data.nodes, "expected_relationships": data.relationships,
        "operator_name_conflicts": len(data.name_conflicts),
    }, ensure_ascii=False), flush=True)
    if args.mode == "dry-run":
        return
    api = QueryAPI(args.credentials, read_only=args.mode != "load")
    print(f"target: {api.target}", flush=True)
    if args.mode == "load":
        totals = run(api, data, args.batch_size, max_retries=args.max_retries)
        print("write counters:", json.dumps(totals), flush=True)
    nodes, relationships = graph_counts(api, max_retries=args.max_retries)
    print(json.dumps({
        "nodes": nodes, "relationships": relationships,
        "total_nodes": sum(nodes.values()), "total_relationships": sum(relationships.values()),
    }), flush=True)
    if args.mode != "probe" and (nodes != data.nodes or relationships != data.relationships):
        raise RuntimeError("Graph counts differ from the processed data for this scope")


if __name__ == "__main__":
    try:
        main()
    except (KeyError, OSError, ValueError, RuntimeError) as exc:
        sys.exit(str(exc))
