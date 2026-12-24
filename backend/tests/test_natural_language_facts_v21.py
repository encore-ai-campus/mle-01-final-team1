from copy import deepcopy
from datetime import date
import pytest

from agent.profile.basic_profile_candidates import extract_basic_profile_candidates
from agent.profile.natural_language_facts import parse_korean_age, extract_current_residences
from agent.profile.information_normalizer import normalize_value
from agent.profile.evidence_validation import verify_information_evidence
from agent.profile.extraction_pipeline import run_extraction_pipeline
from agent.profile.information_resolution import resolve_processed_candidates
from agent.profile.profile_persistence_pipeline import run_profile_persistence_pipeline
from agent.profile.information_projection import project_information

AGE='basic_profile.age'
EMP='basic_profile.employment_status'
REG='basic_profile.region_sido'


def verify(text,field,value,quote):
    return verify_information_evidence({'field':field,'value':value,'quote':quote,
        'status':'extracted','method':'llm','subject':'self','context':'actual',
        'assertion':'statement','turn_id':'v21'},user_text=text,turn_id='v21')


@pytest.mark.parametrize('word,value',[
    ('열여섯',16),('스물셋',23),('서른여섯',36),('마흔둘',42),
    ('쉰넷',54),('예순한',61),('일흔여덟',78),('여든아홉',89),
    ('아흔일곱',97),('백',100),('백십구',119),('백이십',120),
    ('십육',16),('이십삼',23),('삼십육',36),('스무',20),('영',0),
])
def test_exact_korean_age_round_trip(word,value):
    text=f'제 나이는 {word} 살입니다.'
    candidates=extract_basic_profile_candidates(text)
    found=[x for x in candidates if x['field'] in ('age',AGE)]
    assert len(found)==1 and found[0]['raw_value']==value
    assert found[0]['quote'] in text
    assert normalize_value(AGE,word+' 살')==value
    assert verify(text,AGE,value,found[0]['quote'])['status']=='verified'


@pytest.mark.parametrize('word',['서른쯤','백스무','스물다섯에서서른','스물세~서른',
                                      '약 서른','삼십 정도','삼십이상','만 나이 모름',True,121])
def test_parser_rejects_non_exact_or_non_lexical_age(word):
    with pytest.raises(ValueError):parse_korean_age(word)


@pytest.mark.parametrize('text',[
    '나이는 약 서른여섯 살입니다.', '서른여섯 살쯤입니다.',
    '서른여섯 살 이상입니다.', '나이는 서른에서 마흔 살 사이입니다.',
    '서른~마흔 살입니다.', '서른여섯 살 정도입니다.',
    '제 나이는 서른여섯 즈음입니다.',
])
def test_uncertain_korean_age_never_verified(text):
    assert verify(text,AGE,36,'서른여섯' if '서른여섯' in text else '마흔')['status']!='verified'


@pytest.mark.parametrize('word', ['서른여섯','삼십육'])
def test_partial_korean_number_quote_rejected(word):
    text=f'저는 {word} 살입니다.'
    cut='여섯 살' if '여섯' in word else '육 살'
    assert verify(text,AGE,36,cut)['status']=='unverified'
    short='서른' if word.startswith('서른') else '삼십'
    assert verify(text,AGE,36,short)['status']=='unverified'


def test_repeated_korean_quote_not_attributed():
    text='저는 서른여섯 살이고 동료도 서른여섯 살입니다.'
    assert verify(text,AGE,36,'서른여섯 살')['status']=='unverified'


@pytest.mark.parametrize('text,quote',[
    ('저는 취업 준비를 하고 있습니다.','취업 준비를 하고 있습니다'),
    ('최근에는 구직 활동 중이에요.','구직 활동 중이에요'),
    ('저는 취준생입니다.','취준생입니다'),
    ('요즘 구직 활동을 하고 있어요.','구직 활동을 하고 있어요'),
])
def test_explicit_job_search_and_bad_values(text,quote):
    assert verify(text,EMP,'job_seeking',quote)['status']=='verified'
    assert verify(text,EMP,'employed',quote)['status']=='mismatch'
    assert verify(text,REG,'서울특별시',quote)['status']=='unverified'
    assert not any(x['field'].startswith('financial_profile.') or x['field']=='basic_profile.has_regular_income'
                   for x in extract_basic_profile_candidates(text))


@pytest.mark.parametrize('text,region,quote',[
    ('지난달 말고 이번에 대전으로 이사했어요.','대전광역시','대전으로 이사했어요'),
    ('제 실제 주소는요. 울산에서 거주 중이에요.','울산광역시','울산에서 거주 중이에요'),
    ('퇴근하고 인천시로 이사왔어요.','인천광역시','인천시로 이사왔어요'),
    ('동생은 대구에서 살고 있어요.','대구광역시','대구에서 살고 있어요'),
])
def test_current_region_quotes(text,region,quote):
    assert verify(text,REG,region,quote)['status']=='verified'
    wrong='서울특별시' if region!='서울특별시' else '부산광역시'
    assert verify(text,REG,wrong,quote)['status']=='mismatch'
    assert verify(text,EMP,'employed',quote)['status']=='unverified'


@pytest.mark.parametrize('text',[
    '내년에 대전으로 이사할 예정이에요.',
    '대전으로 이사했으면 좋겠어요.',
    '만약 대전으로 이사했다면 어떻게 될까요?',
    '앞으로 대전에서 거주 중이라고 가정해 주세요.',
    '예전에 대전으로 이사했어요.',
    '대전에서 살고 싶어요.',
])
def test_new_residence_grammar_does_not_turn_plans_into_current_facts(text):
    assert extract_current_residences(text)==[]


def test_unrelated_and_repeated_non_numeric_evidence():
    text='저는 구직 활동 중이에요. 동생은 인천으로 이사했어요.'
    assert verify(text,EMP,'job_seeking','인천으로 이사했어요')['status']=='unverified'
    assert verify(text,REG,'인천광역시','구직 활동 중이에요')['status']=='unverified'
    repeated='구직 활동 중이에요. 다시 말하면 구직 활동 중이에요.'
    assert verify(repeated,EMP,'job_seeking','구직 활동 중이에요')['status']=='unverified'


@pytest.mark.parametrize('subject,context,assertion',[
    ('other','actual','statement'),('self','hypothetical','statement'),
    ('self','actual','negation'),('self','actual','correction'),
    ('unknown','actual','statement'),
])
@pytest.mark.parametrize('text',[
    '동생은 취준생입니다.', '가정상 구직 활동 중이에요.',
    '대전으로 이사했어요.',
    # 단일 본인 진술은 분류 모델을 생략하므로, 라벨 차단은 모델이 필요한 문장으로 검증한다.
    '저는 서른여섯 살입니다. 상담을 진행해 주세요.',
])
def test_downstream_labels_still_block_permanent_candidates(text,subject,context,assertion):
    def classified(request):
        return {'classifications':[{'candidate_id':x['candidate_id'],'subject':subject,
            'context':context,'assertion':assertion} for x in request['candidates']]}
    result=run_extraction_pipeline(text,turn_id='v21',classification_model=classified)
    resolved=resolve_processed_candidates(result['processed_information'])
    assert all(x['status']!='profile_candidate' for x in resolved)
    original=deepcopy(resolved)
    def read(fields):
        out={}
        for field in fields:
            domain,leaf=field.split('.');out.setdefault(domain,{})[leaf]=None
        return out
    persistence=run_profile_persistence_pipeline(resolved,read,as_of=date(2026,12,23))
    assert persistence['decisions']==[]
    assert resolved==original
    obs=project_information(persistence['candidates'],turn_id='v21',consultation_id='c21')
    if subject in ('other','unknown') or assertion=='negation':assert obs==[]


def test_two_people_two_numbers_and_correction_values_preserved():
    text='저는 서른여섯 살이고 동생은 마흔둘 살입니다. 나이는 서른일곱 살로 정정합니다.'
    ages=[x['raw_value'] for x in extract_basic_profile_candidates(text) if x['field'] in ('age',AGE)]
    assert sorted(ages)==[36,37,42]


def test_age_stays_consultation_only_and_does_not_infer_birth_date():
    def classifier(r):return {'classifications':[{'candidate_id':x['candidate_id'],
        'subject':'self','context':'actual','assertion':'statement'} for x in r['candidates']]}
    r=run_extraction_pipeline('저는 서른여섯 살입니다.',turn_id='v21',classification_model=classifier)
    resolved=resolve_processed_candidates(r['processed_information'])
    assert len(resolved)==1 and resolved[0]['status']=='consultation_only'
    assert all(x['information']['field']!='basic_profile.birth_date' for x in resolved)


def test_mixed_numeric_uncertainty_remains_conservative():
    text='저는 서른여섯 살이고 월 생활비는 약 90만원입니다.'
    # Reproduces the cross-field limitation; deliberately not relaxed in V2.1.
    assert verify(text,AGE,36,'서른여섯 살')['status']!='verified'


@pytest.mark.parametrize('text,field,value,quote',[
    ('저는 취준생입니다.',EMP,'job_seeking','취준'),
    ('동료는 부산으로 이사했어요.',REG,'부산광역시','산'),
    ('현재 울산에서 거주 중입니다.',REG,'울산광역시','산'),
    ('저는 취준생입니다.',EMP,'job_seeking','취준생입니다. 없는 말'),
    ('대구로 이사했어요.',REG,'대구광역시','대전'),
])
def test_lexical_fragment_or_absent_quote_never_verified(text,field,value,quote):
    if quote not in text:
        with pytest.raises(ValueError):verify(text,field,value,quote)
    else:assert verify(text,field,value,quote)['status']!='verified'


def test_existing_conflicting_value_and_explicit_negation_block_new_write():
    from agent.profile.information_resolution import resolve_processed_information
    text='현재 구직 활동 중이에요. 직장인이 아닙니다.'
    info={'field':EMP,'value':'job_seeking','quote':'구직 활동 중이에요',
          'status':'extracted','method':'rule','subject':'self','context':'actual',
          'assertion':'statement','turn_id':'v21'}
    negative={**info,'value':'employed','quote':'직장인이 아닙니다','assertion':'negation'}
    candidates=[resolve_processed_information({'information':info,'evidence':verify(text,EMP,'job_seeking',info['quote'])}),
                resolve_processed_information({'information':negative,'evidence':{'status':'unverified','reason':'no_matching_rule_evidence'}})]
    old={'basic_profile':{'employment_status':'employed'}}
    result=run_profile_persistence_pipeline(candidates,lambda fields:deepcopy(old),as_of=date(2026,12,23))
    assert result['decisions']==[]
    assert result['candidates'][0]['status']=='needs_clarification'


@pytest.mark.parametrize('codebook', [None, {'regions':{
    'seoul':{'sido':'서울특별시','sigungu':'마포구'},
    'busan':{'sido':'부산광역시','sigungu':'해운대구'},
}}])
def test_inconsistent_administrative_pair_cannot_write(codebook):
    def classify(r):return {'classifications':[{'candidate_id':x['candidate_id'],'subject':'self',
        'context':'actual','assertion':'statement'} for x in r['candidates']]}
    r=run_extraction_pipeline('부산 마포구에서 거주 중이에요.',turn_id='v21',classification_model=classify)
    def read(fields):
        d={}
        for path in fields:
            domain,leaf=path.split('.');d.setdefault(domain,{})[leaf]=None
        return d
    p=run_profile_persistence_pipeline(resolve_processed_candidates(r['processed_information']),read,
                                      as_of=date(2026,12,23),codebook=codebook)
    assert p['decisions']==[]


def test_historical_request_in_separate_sentence_does_not_hide_completed_move():
    assert len(extract_current_residences('예전 상담을 보고 싶어요. 대전으로 이사했어요.'))==1
    assert extract_current_residences('예전에 '+('오래 살던 집 이야기를 하자면 '*8)+'대전으로 이사했어요.')==[]


@pytest.mark.parametrize('text,field,value,quote',[
    ('저는 울산에서 거주 중이에요.',REG,'울산광역시','울산에서 거주 중'),
    ('현재 구직 활동 중이며 면접을 보고 있습니다.',EMP,'job_seeking','구직 활동 중'),
])
def test_complete_quoted_predicate_without_polite_ending_is_evidence(text,field,value,quote):
    assert verify(text,field,value,quote)['status']=='verified'
