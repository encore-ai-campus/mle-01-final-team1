"""Optimization boundaries and real payloads through mocked transport, no APIs."""
from copy import deepcopy
import json
from unittest.mock import Mock, patch

import pytest

from agent.profile.extraction_pipeline import run_extraction_pipeline
from agent.profile.information_extraction import extract_rule_information
from agent.profile.deterministic_context import simple_statement_proof
from agent.profile.context_classifier import classify_extracted_information


def labels(request):
    return {'classifications':[{'candidate_id':x['candidate_id'],'subject':'self',
            'context':'actual','assertion':'statement'} for x in request['candidates']]}


def pipeline(text, fallback, classifier, **kwargs):
    return run_extraction_pipeline(text,turn_id='v4-test',fallback_model=fallback,
                                   classification_model=classifier,**kwargs)


@pytest.mark.parametrize('text',[
    '저는 34살입니다.', '제 나이는 스물아홉 살이에요.', '저의 나이는 41세입니다.',
    '저는 학생입니다.', '저는 취준생입니다.', '저는 자영업자입니다.',
    '제 세후 월급은 365만원입니다.', '저의 월 실수령액은 280만 원입니다.',
    '제 세전 연봉은 5800만원입니다.', '제 가구원 수는 본인 포함 3명입니다.',
    '저의 월 저축 가능액은 62만원입니다.',
])
def test_complete_statement_preserves_information_without_llm(text):
    fallback=Mock(return_value={'candidates':[]});classifier=Mock(side_effect=labels)
    with patch('agent.profile.extraction_pipeline.simple_statement_proof',return_value=None):
        reference=pipeline(text,fallback,classifier)
    fallback.assert_called_once();classifier.assert_called_once()
    fallback.reset_mock();classifier.reset_mock()
    # Proof results are reused, not normalized/verified again in the pipeline.
    with patch('agent.profile.extraction_pipeline.normalize_extracted_information',side_effect=AssertionError('duplicate normalization')), \
         patch('agent.profile.extraction_pipeline.verify_normalized_information',side_effect=AssertionError('duplicate evidence')):
        result=pipeline(text,fallback,classifier)
    assert result['processed_information']==reference['processed_information']
    assert result['extraction']==reference['extraction']
    fallback.assert_not_called();classifier.assert_not_called()


@pytest.mark.parametrize('text',[
    '적금이 뭔가요?', '복리의 개념을 설명해 주세요.', '적금과예금의 차이를 알려줘.',
    '우대 금리가 무엇인가요?',
])
def test_explanation_is_not_a_profile_statement(text):
    f=Mock(side_effect=AssertionError('no profile'));c=Mock(side_effect=AssertionError('no candidates'))
    assert pipeline(text,f,c)['processed_information']==[]
    f.assert_not_called();c.assert_not_called()


@pytest.mark.parametrize('text',[
    '저는 34살이고 동생은 26살입니다.',
    '저는 34살이고 부산으로 이사했어요.',
    '저는 34살이 아닙니다.', '저는 34살이 아니라 35살입니다.',
    '제 나이를 34살로 정정합니다.', '저는 34살이라고 가정해 주세요.',
    '내년이면 34살입니다.', '제 나이는 서른 즈음입니다.',
    '제 나이는 30세에서 34세 사이입니다.', '제 나이는 쉰 근처로만 알아요.',
    '월급은 310만원입니다.', '저는 34살입니다. 월급은 310만원입니다.',
    '적금이 뭔가요? 제 나이는 34살입니다.',
    '지난 추천을 보여줘. 새로 학생이 됐어요.',
    '친구는 학생입니다.', '저는 학생인가요?', '저는 학생입니다. 제 프로필을 알려줘.',
    '저는 34살입니다. 제 가구원은 본인 포함 3명입니다.',
    '제 월 저축 가능액은 약 62만원입니다.', '저는 가족과 삽니다.',
])
def test_uncertain_or_extra_information_retains_fallback_and_one_batch(text):
    f=Mock(return_value={'candidates':[]});c=Mock(side_effect=labels)
    result=pipeline(text,f,c)
    f.assert_called_once()
    if result['extraction']['information']:
        c.assert_called_once()
    else:
        c.assert_not_called()


def test_rule_failure_unresolved_income_and_bad_contracts_are_not_hidden():
    for extraction in [
        {'status':'failed','reason':'failure','information':[]},
        {'status':'partial','information':[]},
    ]:
        assert simple_statement_proof('저는 34살입니다.',extraction,turn_id='t') is None
    f=Mock(return_value={'candidates':[]});c=Mock(side_effect=labels)
    r=pipeline('월급 310만원입니다.',f,c)
    assert r['extraction']['unresolved_candidates']
    assert 'financial_profile.monthly_net_income_krw' not in f.call_args.args[0]['allowed_fields']
    with pytest.raises(ValueError):pipeline('저는 34살입니다.',f,c,allowed_fields=['not_a_field'])
    result=pipeline('저는 34살입니다.',Mock(),Mock(),allowed_fields=['total_assets_krw'])
    assert result['processed_information'][0]['information']['field']=='basic_profile.age'


def test_same_field_supplement_is_not_suppressed_and_unrequested_facts_survive():
    text='저는 34살이고 동생 나이는 twenty-six입니다.'
    f=Mock(return_value={'candidates':[{'field':'basic_profile.age','raw_value':26,'quote':'twenty-six'}]})
    c=Mock(side_effect=labels);r=pipeline(text,f,c,allowed_fields=['age'])
    assert {x['value'] for x in (p['information'] for p in r['processed_information'])}=={34,26}
    assert f.call_args.args[0]['allowed_fields']==['basic_profile.age']
    assert len(c.call_args.args[0]['candidates'])==2


def test_dedup_expands_labels_and_preserves_all_original_candidates():
    text='제 나이는 34살입니다.';ex=extract_rule_information(text,turn_id='t')
    ex['information']+=deepcopy(ex['information']);before=deepcopy(ex);c=Mock(side_effect=labels)
    result,classified=classify_extracted_information(text,ex,turn_id='t',model=c)
    assert len(c.call_args.args[0]['candidates'])==1
    assert [x['candidate_id'] for x in classified['classifications']]==['c1','c2']
    assert len(result['information'])==2 and ex==before


@pytest.mark.parametrize('difference',['scope','raw_type','repeated_quote'])
def test_contextual_duplicates_are_not_collapsed(difference):
    text='제 나이는 34살입니다.';ex=extract_rule_information(text,turn_id='t')
    ex['information']+=deepcopy(ex['information'])
    if difference=='scope':ex['information'][1]['scope']={'scope_type':'consultation','scope_id':'x'}
    elif difference=='raw_type':ex['information'][1]['raw_value']='34'
    else:text+=' 친구는 34살입니다.'
    c=Mock(side_effect=labels);classify_extracted_information(text,ex,turn_id='t',model=c)
    assert len(c.call_args.args[0]['candidates'])==2


def test_models_still_fail_closed_after_dedup():
    text='제 나이는 34살입니다.';ex=extract_rule_information(text,turn_id='t')
    ex['information']+=deepcopy(ex['information'])
    result,status=classify_extracted_information(text,ex,turn_id='t',model=lambda _: {'classifications':[]})
    assert status['status']=='failed'
    assert all(x['subject']=='unknown' for x in result['information'])


@pytest.mark.parametrize('role',['fallback','classification'])
def test_compact_wire_payload_preserves_instructions_and_contract(monkeypatch,role):
    from agent.graph.execution_policy import budget_scope,ExecutionBudget
    if role=='fallback':
        import agent.profile.fallback_extraction_api as api
        client=api.OpenAIFallbackExtractor('local-test-key','model')
        request={'user_text':'제 나이는 34살입니다.','allowed_fields':['basic_profile.age'],
                 'existing_candidates':[],'unresolved_income_quotes':[]}
        response={'candidates':[]};name='extract_missing_candidates'
    else:
        import agent.profile.context_classification_api as api
        client=api.OpenAIContextClassifier('local-test-key','model')
        request={'user_text':'제 나이는 34살입니다.','candidates':[{'candidate_id':'c1','field':'basic_profile.age','raw_value':34,'quote':'34살'}]}
        response=labels(request);name='classify_candidates'
    captured=[]
    class Reply:
        def __enter__(self):return self
        def __exit__(self,*a):return False
        def read(self):return json.dumps({'status':'completed','usage':{'input_tokens':10,'output_tokens':5,'total_tokens':15},
            'output':[{'type':'function_call','name':name,'arguments':json.dumps(response)}]}).encode()
    def opener(req,**kwargs):captured.append(req.data);return Reply()
    monkeypatch.setattr(api,'urlopen',opener)
    with budget_scope(ExecutionBudget(seconds=180,max_calls=8,policy='agent_evaluation')):
        assert client(request)==response
    wire=captured[0];payload=json.loads(wire)
    assert payload['instructions']==api.SYSTEM_PROMPT
    assert json.loads(payload['input'])==request
    assert payload['input']==json.dumps(request,ensure_ascii=False,allow_nan=False,separators=(',',':'))
    assert len(wire)<len(json.dumps(payload,ensure_ascii=False).encode())
    if role=='fallback':
        assert payload['tools'][0]['parameters']['properties']['candidates']['items']['properties']['field']['enum']==['basic_profile.age']
