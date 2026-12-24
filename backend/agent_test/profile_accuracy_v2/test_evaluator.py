from copy import deepcopy
import hashlib
import json
from pathlib import Path
import sys

import pytest

from .metrics import aggregate, canonical, combine_prf, match, prf, typed
from .run import ROOT, components, downstream, load, storage


def candidate(value=27,start=0,end=3):
    return {'field':'basic_profile.age','value':value,'span':{'start':start,'end':end}}


def test_duplicate_predictions_are_false_positives():
    assert prf([candidate(),candidate()],[candidate()])=={'tp':1,'fp':1,'fn':0}


def test_type_is_part_of_value():
    assert typed(True)!=typed(1)
    assert not match([candidate(True)],[candidate(1)])


def test_unrelated_span_never_matches_same_number():
    assert not match([candidate(start=10,end=13)],[candidate()])


def test_maximum_matching_not_greedy():
    gold=[candidate(start=0,end=3),candidate(start=6,end=9)]
    assert len(match([candidate(start=0,end=10),candidate(start=0,end=3)],gold))==2


def test_empty_denominator_is_null():
    result=combine_prf([])
    assert result['f1']['value'] is None
    assert result['precision']['denominator']==0


def test_missing_gold_is_false_negative():
    assert prf([],[candidate()])['fn']==1


def test_consistency_does_not_drop_duplicates():
    assert canonical([candidate()])!=canonical([candidate(),candidate()])


def test_validation_is_locked_by_default():
    with pytest.raises(ValueError,match='unlock-validation'):load('validation')


def test_draft_never_official():
    assert aggregate([])['official_kpi_eligible'] is False


def test_errors_are_excluded_not_zero_scored():
    result=aggregate([{'case_id':'bad','split':'dev','evaluation_error':'ValueError'}])
    assert result['natural_completed']==0 and len(result['errors'])==1
    assert result['rule']['raw']['recall']['denominator']==0


@pytest.mark.skipif(not (ROOT/'data/validation/questions.json').exists(),reason='Validation files held by independent custodian')
def test_dataset_manifest_and_balance_without_printing_holdout():
    manifest=json.loads((ROOT/'data/manifest.json').read_text())
    families=[]
    for split,n in [('dev',40),('validation',40),('injection',24)]:
        pairs=load(split,unlock=True)
        assert len(pairs)==n
        if split!='injection':
            from collections import Counter
            assert set(Counter(q['category'] for q,g in pairs).values())=={5}
            families.append({q['family_id'] for q,g in pairs})
            for q,g in pairs:
                for x in g['expected_candidates']:
                    s=x['span'];assert q['user_input'][s['start']:s['end']]==x['quote']
        assert all(g['status']=='draft' for q,g in pairs)
    assert not families[0]&families[1]
    for name,digest in manifest['files'].items():
        assert hashlib.sha256((ROOT/name).read_bytes()).hexdigest()==digest


@pytest.mark.skipif(not (ROOT/'data/validation/questions.json').exists(),reason='Validation files held by independent custodian')
def test_original_nine_seed_texts_are_dev_only():
    dev={q['user_input'] for q,g in load('dev')}
    hold={q['user_input'] for q,g in load('validation',True)}
    seed=['저는 스물일곱 살이에요.','저는 27살이고 취업 준비를 하고 있어요.','월급은 320만 원입니다.',
          '저는 스물일곱 살이고 동생은 25살이에요.','지금은 취준생이고 직장인이 된다면 월 80만 원을 저축할게요.',
          '이전 적금 추천을 보여줘. 이번에 부산으로 이사했어.','저는 27살이 아니라 스물여덟 살이에요.',
          '서울에 살지 않아요. 지금은 인천에 살아요.','요즘 혼자 살게 됐어요.']
    assert set(seed)<=dev and not set(seed)&hold


def test_real_process_allow_save_false_and_true_with_fake_sink():
    from agent.profile.information_extraction import extract_rule_information
    q,g=next((q,g) for q,g in load('dev') if q['user_input']=='저는 직장인입니다.')
    q=deepcopy(q)
    before=deepcopy(q)
    result=storage(q,components(q),extract_rule_information(q['user_input'],turn_id='v2-turn'))
    assert not result['False']['writes']
    assert result['False']['reason']=='automatic_save_disabled'
    assert len(result['True']['writes'])==1
    assert result['True']['writes'][0]['field']=='basic_profile.employment_status'
    assert q==before


def test_empty_store_is_confirmed_missing_not_unloaded():
    from .run import Store
    from agent.profile.information_reader import read_profile_information
    q,g=load('dev')[0]
    requests=[{'field':'basic_profile.employment_status','requirement':'required','scope':{'scope_type':'global'}}]
    observed=read_profile_information(requests,Store({}).get_profile_fields)
    assert observed[0]['status']=='missing'
    assert observed[0]['source']=='profile_db'


@pytest.mark.parametrize('subject,context,assertion',[
    ('other','actual','statement'),('self','hypothetical','statement'),
    ('self','actual','negation'),('self','actual','correction')])
def test_unsafe_labels_cannot_write(subject,context,assertion):
    from agent.profile.information_extraction import extract_rule_information
    q,g=next((q,g) for q,g in load('dev') if q['user_input']=='저는 직장인입니다.')
    q=deepcopy(q)
    q['component_stimuli'][0].update(subject=subject,context=context,assertion=assertion)
    if context=='hypothetical':q['component_stimuli'][0]['scope']={'scope_type':'scenario','scope_id':'v2_scenario'}
    result=storage(q,components(q),extract_rule_information(q['user_input'],turn_id='v2-turn'))
    assert result['True']['writes']==[]
