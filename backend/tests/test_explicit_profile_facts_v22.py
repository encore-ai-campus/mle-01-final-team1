from copy import deepcopy
from datetime import date
import pytest

from agent.profile.basic_profile_candidates import extract_basic_profile_candidates
from agent.profile.financial_profile_candidates import extract_financial_profile_candidates
from agent.profile.information_normalizer import normalize_value
from agent.profile.evidence_validation import verify_information_evidence
from agent.profile.extraction_pipeline import run_extraction_pipeline
from agent.profile.information_resolution import resolve_processed_candidates
from agent.profile.profile_persistence_pipeline import run_profile_persistence_pipeline
from agent.profile.information_projection import project_information

H='basic_profile.household_size'
C='financial_profile.reported_monthly_savings_capacity_krw'
I='financial_profile.monthly_net_income_krw'
E='basic_profile.employment_status'
S='basic_profile.region_sido'


def evidence(text,field,value,quote):
    return verify_information_evidence({'field':field,'value':value,'quote':quote,
        'status':'extracted','method':'llm','subject':'self','context':'actual',
        'assertion':'statement','turn_id':'v22'},user_text=text,turn_id='v22')


def run(text,subject='self',context='actual',assertion='statement',existing=None):
    def classified(r):return {'classifications':[{'candidate_id':c['candidate_id'],
        'subject':subject,'context':context,'assertion':assertion} for c in r['candidates']]}
    result=run_extraction_pipeline(text,turn_id='v22',classification_model=classified)
    def read(fields):
        out={}
        for field in fields:
            d,f=field.split('.');out.setdefault(d,{})[f]=(existing or {}).get(d,{}).get(f)
        return out
    candidates=resolve_processed_candidates(result['processed_information'])
    persistence=run_profile_persistence_pipeline(candidates,read,as_of=date(2026,12,23))
    observations=project_information(persistence['candidates'],turn_id='v22',consultation_id='ctx')
    return result,persistence,observations


@pytest.mark.parametrize('text,value',[
    ('우리 가구원은 본인을 포함해서 5명입니다.',5),
    ('가구원 수는 나를 포함해 네 명입니다.',4),
    ('가구 인원은 자신을 포함하여 여섯 명이에요.',6),
    ('가구는 저 포함 7명입니다.',7),
    ('가구원은 저를 포함한 십이 명입니다.',12),
    ('본인과 남편만 같은 가구를 이루고 있습니다.',2),
    ('저와 아내만 동일한 가구를 구성해요.',2),
    ('저와 배우자만 같은 가구입니다.',2),
])
def test_explicit_household_value_and_evidence(text,value):
    rows=[x for x in extract_basic_profile_candidates(text)if x['field']==H]
    assert len(rows)==1 and rows[0]['raw_value']==value
    assert evidence(text,H,value,rows[0]['quote'])['status']=='verified'
    assert not any(x['field']in ('basic_profile.marital_status','basic_profile.owns_home')for x in rows)


@pytest.mark.parametrize('text',[
    '저 혼자 살아요.', '현재 자취 중입니다.',
    '배우자와 둘이 같은 집에 거주해요.', '가족은 저를 포함해서 다섯 명입니다.',
    '동거인은 세 명입니다.', '본인 포함 4명입니다.',
    '가구원은 본인 제외 네 명입니다.',
    '가구원은 본인 포함 다섯 명 정도입니다.',
    '가구원은 본인 포함 네 명 이상입니다.',
    '가구원은 본인 포함 두 명이나 세 명입니다.',
    '대략 우리 가구는 본인 포함 다섯 명입니다.',
    '가구원은 본인 포함 세 명이지만 본인은 미포함입니다.',
    '가구원은 본인 포함 4.5명입니다.', '가구원은 본인 포함 -4명입니다.',
    '본인과 배우자만 같은 가구인지는 모르겠어요.',
    '가구원은 본인 포함 영 명입니다.',
    '이 정책에서는 가구원은 본인 포함 세 명으로 계산합니다.',
    '지원금 산정 기준의 가구원은 본인 포함 네 명입니다.',
    '청약 기준에서 본인과 배우자만 같은 가구입니다.',
])
def test_no_household_inference_or_exactification(text):
    assert not [x for x in extract_basic_profile_candidates(text)if x['field']==H]


@pytest.mark.parametrize('raw,value',[('다섯 명',5),('십이 명',12),('두 명',2),('7명',7)])
def test_exact_household_normalization(raw,value):
    assert normalize_value(H,raw)==value


@pytest.mark.parametrize('raw',['두세 명','다섯 명쯤','세 명 이상','본인과 배우자','영 명',True])
def test_household_normalizer_does_not_interpret_semantics(raw):
    with pytest.raises(ValueError):normalize_value(H,raw)


@pytest.mark.parametrize('text,value',[
    ('지금 매달 저축할 수 있는 금액은 55만원입니다.',550000),
    ('매월 실제로 저축 가능한 돈은 1,200,000원이에요.',1200000),
    ('월마다 저축을 할 수 있는 돈은 75만 원이다.',750000),
    ('매월 저축할 수 있는 돈은 60만원',600000),
])
def test_actual_monthly_capacity(text,value):
    rows=[x for x in extract_financial_profile_candidates(text)if x['field']==C]
    assert len(rows)==1 and rows[0]['raw_value']==value
    assert evidence(text,C,value,rows[0]['quote'])['status']=='verified'
    result,p,obs=run(text)
    assert any(x.get('value')==value and x['status']=='available'for x in obs)
    assert any(x['field']==C and x['action']=='create'for x in p['decisions'])


@pytest.mark.parametrize('text',[
    '이번 적금에는 매달 55만원을 납입할 계획이에요.',
    '매월 55만원씩 저축하고 싶어요.',
    '과거에는 매월 저축할 수 있는 돈은 55만원이었습니다.',
    '예전 매월 저축할 수 있는 돈은 55만원',
    '매월 저축 가능한 금액은 55만원일 것 같아요.',
    '매월 저축할 수 있는 돈은 약 55만원입니다.',
    '매월 저축 가능한 돈은 55만원에서 65만원 사이입니다.',
    '매월 저축 가능한 돈은 55만원 정도입니다.',
])
def test_new_capacity_grammar_does_not_convert_plans_or_uncertainty(text):
    assert not [x for x in extract_financial_profile_candidates(text)if x['field']==C]


@pytest.mark.parametrize('text,field,value',[
    ('가구원은 본인 포함 다섯 명입니다.',H,5),
    ('매월 저축 가능한 돈은 55만원입니다.',C,550000),
    ('세후 월급은 250만원입니다.',I,2500000),
    # 단일 본인 진술은 분류 모델을 생략하므로, 라벨 차단은 모델이 필요한 문장으로 검증한다.
    ('저는 취준생입니다. 상담을 진행해 주세요.',E,'job_seeking'),
    ('울산에서 거주 중입니다.',S,'울산광역시'),
])
@pytest.mark.parametrize('subject,context,assertion',[
    ('other','actual','statement'),('self','hypothetical','statement'),
    ('self','consultation','statement'),('self','actual','negation'),
    ('self','actual','correction'),('unknown','actual','statement'),
])
def test_every_field_keeps_unsafe_labels_out_of_profile(text,field,value,subject,context,assertion):
    result,p,obs=run(text,subject,context,assertion)
    assert any(x['information']['field']==field for x in result['processed_information'])
    assert not [x for x in p['decisions']if x['action']in ('create','update')]
    if subject in ('other','unknown')or assertion=='negation':assert obs==[]
    if context=='hypothetical':assert not any(x['scope']=={'scope_type':'global'}and x['status']=='available'for x in obs)
    from agent_test.profile_accuracy_v2.run import storage
    from agent.profile.information_extraction import extract_rule_information
    processed=deepcopy(result['processed_information'])
    for p in processed:p['information']['turn_id']='v2-turn'
    saved=storage({'user_input':text,'existing_profile':{},'as_of':'2026-12-23'},
                  processed,extract_rule_information(text,turn_id='v2-turn'))
    assert saved['False']['writes']==[] and saved['True']['writes']==[]


@pytest.mark.parametrize('text,field,right,wrong,quote',[
    ('가구원은 본인 포함 다섯 명입니다.',H,5,6,'다섯 명'),
    ('매월 저축 가능한 돈은 55만원입니다.',C,550000,560000,'55만원'),
    ('세후 월급은 250만원입니다.',I,2500000,2600000,'250만원'),
    ('저는 취준생입니다.',E,'job_seeking','employed','취준생'),
    ('울산에서 거주 중입니다.',S,'울산광역시','인천광역시','울산'),
])
def test_wrong_value_evidence_is_never_accepted(text,field,right,wrong,quote):
    assert evidence(text,field,right,quote)['status']=='verified'
    assert evidence(text,field,wrong,quote)['status']!='verified'
    with pytest.raises(ValueError):evidence(text,field,right,quote+' 원문에 없음')
    from agent_test.profile_accuracy_v2.run import storage
    from agent.profile.information_extraction import extract_rule_information
    information={'field':field,'value':wrong,'quote':quote,'status':'extracted',
        'subject':'self','context':'actual','assertion':'statement','method':'llm','turn_id':'v2-turn'}
    saved=storage({'user_input':text,'existing_profile':{},'as_of':'2026-12-23'},
        [{'information':information,'evidence':evidence(text,field,wrong,quote)}],
        extract_rule_information(text,turn_id='v2-turn'))
    assert saved['False']['writes']==[] and saved['True']['writes']==[]


@pytest.mark.parametrize('text,field,value,quote',[
    ('본인과 배우자만 같은 가구입니다.',H,2,'배우자'),
    ('본인과 배우자만 같은 가구입니다.',H,2,'가구'),
    ('가구원은 본인 포함 서른세 명입니다.',H,33,'세 명'),
    ('매월 저축 가능한 돈은 55만원입니다.',C,550000,'돈'),
    ('매월 저축 가능한 돈은 55만원입니다.',C,550000,'5만원'),
    ('매월 저축 가능한 돈은 55만원입니다. 가구원은 본인 포함 다섯 명입니다.',C,550000,'다섯 명'),
])
def test_wrong_field_fragment_and_unrelated_span(text,field,value,quote):
    assert evidence(text,field,value,quote)['status']!='verified'


@pytest.mark.parametrize('text,field,value,quote',[
    ('가구원은 본인 포함 다섯 명입니다. 가구원은 본인 포함 다섯 명입니다.',H,5,'본인 포함 다섯 명'),
    ('매월 저축 가능한 돈은 55만원입니다. 매월 저축 가능한 돈은 55만원입니다.',C,550000,'55만원'),
])
def test_repeated_evidence_stays_unverified(text,field,value,quote):
    assert evidence(text,field,value,quote)['status']=='unverified'


@pytest.mark.parametrize('text,field,old,new',[
    ('가구원은 본인 포함 다섯 명입니다.',H,3,5),
    ('매월 저축 가능한 돈은 55만원입니다.',C,350000,550000),
])
def test_existing_profile_update_requires_actual_statement(text,field,old,new):
    domain,leaf=field.split('.');profile={domain:{leaf:old}};before=deepcopy(profile)
    result,p,obs=run(text,existing=profile)
    assert any(d['field']==field and d['action']=='update'and d['value']==new for d in p['decisions'])
    assert profile==before  # Planning does not perform DB writes.
    result,p,obs=run(text,assertion='correction',existing=profile)
    assert p['decisions']==[]


def test_denied_employment_is_a_candidate_not_a_positive_fact():
    text='저는 직장인이 아닙니다.'
    rows=[x for x in extract_basic_profile_candidates(text)if x['field']==E]
    assert len(rows)==1 and rows[0]['raw_value']=='employed'
    result,p,obs=run(text,assertion='negation')
    assert result['processed_information'][0]['evidence']['status']=='verified'
    assert p['decisions']==[]and obs==[]


def test_other_fields_uncertainty_is_still_conservative():
    text='가구원은 본인 포함 다섯 명입니다. 세후 월급은 약 250만원입니다.'
    assert evidence(text,H,5,'본인 포함 다섯 명')['status']=='ambiguous'
