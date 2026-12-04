from scripts import neo4j_ingest


def test_policy_ingestion_preserves_rolling_application_source_data(monkeypatch, tmp_path):
    record = {
        "policy_id": "housing",
        "policy_name": "주거 정책",
        "application_period_code": "0057002",
        "business_start_date": "2026-01-01",
        "business_end_date": "2026-12-31",
        "business_period_note": "상시",
        "support_content": "주거 상담을 제공합니다.",
    }
    monkeypatch.setattr(neo4j_ingest, "read_rows",
                        lambda _, dataset: [record] if dataset == "youth_policy" else [])

    data = neo4j_ingest.prepare(tmp_path, sample=False)
    policy, = data.policies
    assert policy["props"]["application_period_code"] == "0057002"
    assert policy["props"]["business_start_date"] == "2026-01-01"
    assert policy["props"]["business_end_date"] == "2026-12-31"
    assert policy["props"]["business_period_note"] == "상시"
    assert data.relationships["SUPPORTED_BY"] == 5
