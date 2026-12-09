"""Regressions for catalog rate options in Final Advice."""

from urllib.parse import quote

from agent.nodes.output_guard import validate_advice
from agent.nodes.renderer import render_response
from agent.node_agents.search.neo4j_searcher import product_hit
from agent.node_agents.final_advice_agent.agent import prepare_advice, run_final_advice, run_safe_fallback
from agent.node_agents.final_advice_agent.testing.fixtures import ReplayModel, case


def _option(product_id, term, rate_type, *, base=4.1, dataset="deposit"):
    disclosure_id = f"{product_id}:202610"
    code = {"단리": "S", "복리": "M", "변동금리": "C"}[rate_type]
    option_id = f"{disclosure_id}:{code}:{term if term is not None else 'S'}"
    option = {
        "rate_option_id": option_id,
        "disclosure_id": disclosure_id,
        "rate_type": rate_type,
    }
    if base is not None:
        option["base_rate"] = _metric(dataset, option_id, "base_rate", base)
    if term is not None:
        option["term_months"] = _metric(dataset, option_id, "term_months", term, "month")
    return option


def _metric(dataset, option_id, field, value, unit="%/year"):
    ref = (
        f"neo4j:RateOption:{quote(option_id, safe='')}#term_months"
        if field == "term_months"
        else f"{dataset}|{option_id}|{field}|processed"
    )
    return {"value": value, "unit": unit, "evidence_ref": ref}


def _fact(product_id, name, bank, options):
    return {
        "fact_id": f"catalog_rates:{product_id}",
        "entity_ref": {"kind": "product_id", "id": product_id},
        "field": "rate_options",
        "status": "verified",
        "source_kind": "catalog",
        "target_name": name,
        "institution_name": bank,
        "evidence_ref": f"fixture:disclosure:{product_id}",
        "value": options,
    }


def _state(question, *facts):
    state = case("candidate")
    state["messages"] = [{"type": "human", "content": question}]
    state["intent"].update(operation="new", analysis_mode=None, purpose=question)
    output = state["agent_results"]["product"]
    output["evidence_refs"] = [fact["evidence_ref"] for fact in facts]
    output["data"].update(mode="facts", candidates=[], facts=list(facts))
    return state


def test_catalog_rate_does_not_publish_another_options_or_fields_evidence():
    pid = "fss:deposit:test:abc"
    rate = _option(pid, 12, "단리")
    option_id = rate["rate_option_id"]
    wrong_option = _option(pid, 24, "단리")
    rate["base_rate"] = wrong_option["base_rate"]
    rate["min_rate"] = _metric("deposit", option_id, "max_rate", 9.5)
    rate["max_rate"] = _metric("deposit", option_id, "max_rate", 4.5)
    state = _state("정기예금 금리를 알려줘", _fact(pid, "정기예금", "가상은행", [rate]))

    drafts = []
    output = run_final_advice(state, model=ReplayModel(), draft_sink=drafts.append)
    assert output["final_advice"], output["diagnostics"]
    state["final_advice"] = output["final_advice"]
    answer, issues = validate_advice(state, drafts[0])
    assert not issues
    (section,) = answer["sections"]
    assert "최고금리 4.5%/년" in section["body"]
    assert "기본금리" not in section["body"] and "9.5" not in section["body"]
    assert wrong_option["base_rate"]["evidence_ref"] not in section["evidence_refs"]


def test_graph_rate_evidence_requires_matching_record_field_and_value():
    pid = "fss:deposit:test:abc"
    disclosure_id = f"{pid}:202610"
    option_id = f"{disclosure_id}:S:12"
    correct_id = f"deposit|{option_id}|base_rate|processed"
    row = {
        "id": pid, "name": "정기예금", "kind": "deposit", "institution_id": "fixture-bank",
        "disclosure": {"disclosure_id": disclosure_id, "disclosure_month": "202610"},
        "options": [{"rate_option_id": option_id, "term_months": 12, "base_rate": 4.1}],
    }
    correct = {
        "evidence_id": correct_id, "supports_property": "base_rate", "source_field": "base_rate",
        "source_record_key": option_id, "source_value": 4.1,
    }
    invalid_sources = [
        {**correct, "source_record_key": f"{disclosure_id}:S:24"},
        {**correct, "source_field": "max_rate"},
        {**correct, "source_value": 3.1},
    ]

    def read_rate_ref(sources):
        hit = product_hit(row, "2026-10-31", rate_details={option_id: {"evidence": sources}})
        (option,) = hit["key_attributes"]["rate_options"]
        return option["base_rate"]["evidence_ref"]

    assert read_rate_ref(invalid_sources) == f"neo4j:RateOption:{quote(option_id, safe='')}#base_rate"
    assert read_rate_ref([*invalid_sources, correct]) == correct_id


def _render_fallback(state):
    drafts = []
    state['final_advice'] = run_safe_fallback(state, draft_sink=drafts.append)['final_advice']
    state['final_advice'], issues = validate_advice(state, drafts[0])
    assert not issues
    return render_response(state)


def test_public_product_lookup_renders_a_card_with_verified_rates_and_terms():
    pid = 'fss:saving:test:abc'
    rates = _fact(pid, '자유적금', '가상은행', [
        _option(pid, 12, '단리', base=4.1, dataset='savings'),
        _option(pid, 6, '단리', base=3.8, dataset='savings'),
    ])
    for option in rates['value']:
        option['max_rate'] = _metric('savings', option['rate_option_id'], 'max_rate', 4.5)
    eligibility = {
        **rates, 'fact_id': 'eligible', 'field': 'eligible_member',
        'value': '만 14세 이상', 'evidence_ref': 'fixture:eligible',
    }
    state = _state('가상은행 자유적금에 대해서 알려줘', rates, eligibility)
    view = _render_fallback(state)

    assert not view['candidate_cards']
    (card,) = view['product_fact_cards']
    assert (card['name'], card['institution_name']) == ('자유적금', '가상은행')
    assert [option['term_months'] for option in card['rate_options']] == [6, 12]
    assert card['rate_options'][1]['rates'] == {'base_rate': 4.1, 'max_rate': 4.5}
    assert card['details'] == [{'field': 'eligible_member', 'value': '만 14세 이상'}]


def test_public_product_card_preserves_the_selected_period_and_verified_rate():
    pid = 'fss:deposit:test:abc'
    selected = _option(pid, 12, '단리')
    other = _option(pid, 6, '단리')
    selected['max_rate'] = other['base_rate']
    state = _state('정기예금 12개월 단리 금리를 알려줘',
                   _fact(pid, '정기예금', '가상은행', [other, selected]))
    (card,) = _render_fallback(state)['product_fact_cards']
    (option,) = card['rate_options']
    assert option['term_months'] == 12
    assert option['rates'] == {'base_rate': 4.1}


def test_rate_fallback_applies_explicit_conditions_before_display_limit():
    pid = "fss:deposit:test:abc"
    rates = [_option(pid, term, "복리") for term in range(1, 13)]
    rates.extend([_option(pid, 6, "단리"), _option(pid, 12, "단리")])
    state = _state("정기예금 12개월 단리 기본금리를 알려줘", _fact(pid, "정기예금", "가상은행", rates))

    result = run_safe_fallback(state)
    (section,) = result["final_advice"]["sections"]
    assert "12개월 단리" in section["body"]
    assert "복리" not in section["body"] and "6개월" not in section["body"]


def test_loan_range_and_new_loan_average_display_their_source_bases():
    pid = "fss:rent:020000:202610:test:abc"
    option = _option(pid, None, "변동금리", base=None, dataset="loan")
    for field, value, basis in [
        ("min_rate", 5.39, "advertised_range"),
        ("max_rate", 6.09, "advertised_range"),
        ("average_rate", 5.38, "average_new_loans"),
    ]:
        option[field] = _metric("loan", option["rate_option_id"], field, value)
        option[f"{field}_basis"] = basis
    state = _state("전세대출 공시 범위와 평균금리를 알려줘", _fact(pid, "전세대출", "가상은행", [option]))

    _, _, context = prepare_advice(state)
    (ref,) = context["references"]
    assert ref["rate_bases"] == {
        "max_rate": "advertised_range",
        "min_rate": "advertised_range",
        "average_rate": "average_new_loans",
    }
    result = run_final_advice(state, model=ReplayModel())
    (section,) = result["final_advice"]["sections"]
    assert "공시 최저금리 5.39%/년" in section["body"]
    assert "공시 최고금리 6.09%/년" in section["body"]
    assert "신규 대출 평균금리 5.38%/년" in section["body"]


def test_same_named_deposits_keep_institution_in_context_and_display():
    a, b = "fss:deposit:test:a", "fss:deposit:test:b"
    state = _state(
        "두 은행의 정기예금 금리를 알려줘",
        _fact(a, "정기예금", "가상은행가", [_option(a, 12, "단리", base=4.03)]),
        _fact(b, "정기예금", "가상은행나", [_option(b, 12, "단리", base=4.1)]),
    )

    _, _, context = prepare_advice(state)
    assert [ref["institution_name"] for ref in context["references"]] == ["가상은행가", "가상은행나"]
    result = run_final_advice(state, model=ReplayModel())
    (section,) = result["final_advice"]["sections"]
    first, second = section["body"].split(" / ")
    assert "가상은행가 정기예금" in first and "기본금리 4.03%/년" in first
    assert "가상은행나 정기예금" in second and "기본금리 4.1%/년" in second


def test_rate_fallback_keeps_period_and_interest_type_paired():
    pid = "fss:deposit:test:abc"
    rates = [_option(pid, term, kind) for term in (12, 24) for kind in ("단리", "복리")]
    question = "정기예금 12개월 단리와 24개월 복리 금리를 비교해줘"
    state = _state(question, _fact(pid, "정기예금", "가상은행", rates))

    result = run_safe_fallback(state)
    (section,) = result["final_advice"]["sections"]
    body = section["body"]
    assert "12개월 단리" in body and "24개월 복리" in body
    assert "12개월 복리" not in body and "24개월 단리" not in body


def test_rate_fallback_applies_an_explicit_interest_type_exclusion():
    pid = "fss:deposit:test:abc"
    rates = [_option(pid, 12, kind) for kind in ("단리", "복리")]
    question = "복리 제외하고 정기예금 12개월 금리를 알려줘"
    state = _state(question, _fact(pid, "정기예금", "가상은행", rates))

    result = run_safe_fallback(state)
    (section,) = result["final_advice"]["sections"]
    assert "12개월 단리" in section["body"]
    assert "복리" not in section["body"]


def test_rate_fallback_keeps_options_within_a_requested_period_range():
    pid = "fss:deposit:test:abc"
    rates = [_option(pid, term, "단리") for term in (6, 12, 18, 24, 36)]
    question = "정기예금 12~24개월 단리 금리를 알려줘"
    result = run_safe_fallback(_state(question, _fact(pid, "정기예금", "가상은행", rates)))

    (section,) = result["final_advice"]["sections"]
    body = section["body"]
    assert all(f"{month}개월" in body for month in (12, 18, 24))
    assert all(f"{month}개월" not in body for month in (6, 36))


def test_rate_fallback_distinguishes_when_money_is_needed_from_the_rate_term():
    pid = "fss:deposit:test:abc"
    rates = [_option(pid, term, "단리") for term in (6, 24)]
    question = "24개월 뒤에 쓸 돈인데 지금 6개월 단리 정기예금 금리를 알려줘"
    result = run_safe_fallback(_state(question, _fact(pid, "정기예금", "가상은행", rates)))

    (section,) = result["final_advice"]["sections"]
    assert "6개월 단리" in section["body"]
    assert "24개월" not in section["body"]


def test_rate_fallback_keeps_loan_rate_type_and_repayment_method_paired():
    pid = "fss:rent:020000:202610:test:abc"
    disclosure_id = f"{pid}:202610"
    rates = []
    for kind, rate_type in (("C", "변동금리"), ("F", "고정금리")):
        for method, repayment_type in (("D", "분할상환방식"), ("S", "만기일시상환방식")):
            option_id = f"{disclosure_id}:{kind}:{method}"
            rates.append({
                "rate_option_id": option_id,
                "disclosure_id": disclosure_id,
                "rate_type": rate_type,
                "repayment_type": repayment_type,
                "min_rate": _metric("loan", option_id, "min_rate", 4.0),
            })
    question = "변동금리 분할상환과 고정금리 만기일시상환을 비교해줘"
    result = run_safe_fallback(_state(question, _fact(pid, "전세대출", "가상은행", rates)))

    (section,) = result["final_advice"]["sections"]
    body = section["body"]
    assert "변동금리 분할상환" in body and "고정금리 만기일시상환" in body
    assert "변동금리 만기일시상환" not in body and "고정금리 분할상환" not in body

def test_lookup_explains_verified_rates_without_comparison_or_composition_model():
    pid = "fss:deposit:test:abc"
    state = _state("가상은행 정기예금을 알려줘", _fact(pid, "정기예금", "가상은행", [_option(pid, 12, "단리")]))
    state["intent"]["analysis_mode"] = "candidate_compare"
    state["workflow_report"] = {"template_gate": {"decision": "direct", "template_id": "product_lookup"}}
    drafts = []
    result = run_final_advice(state, draft_sink=drafts.append, model=ReplayModel())
    assert result["diagnostics"]["model_calls"] == 0
    state["final_advice"] = result["final_advice"]
    answer, issues = validate_advice(state, drafts[0])
    assert not issues
    assert "4.1%" in str(answer["sections"])
    assert all("comparison" not in section for section in answer["sections"])


def test_advice_cannot_claim_profile_storage_without_approval():
    draft = {
        "summary": "월 저축 가능액을 프로필에 반영했습니다.",
        "sections": [{"title": "상담 안내", "body": "입력하신 조건을 바탕으로 안내합니다.", "refs": []}],
        "warnings": [],
    }
    output = run_final_advice(case("general"), model=ReplayModel(draft), general=True)
    assert output["final_advice"] is None
    assert output["diagnostics"]["code"] == "UNVERIFIED_PROFILE_SAVE"
