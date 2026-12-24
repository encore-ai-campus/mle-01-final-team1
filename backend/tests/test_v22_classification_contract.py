"""Contract reproduction only; no claim about real model classification quality."""
from copy import deepcopy

from agent.profile.context_classifier import classify_extracted_information
from agent.profile.information_extraction import extract_rule_information
from agent.profile.extraction_pipeline import run_extraction_pipeline
from agent.profile.information_resolution import resolve_processed_candidates
from agent.profile.information_projection import project_information


def label(request):
    return {'classifications':[{'candidate_id':c['candidate_id'],'subject':'self',
        'context':'hypothetical','assertion':'statement'} for c in request['candidates']]}


def test_classifier_preserves_three_axes_without_manufacturing_server_scope():
    text='만약 제 가구가 1인 가구입니다.'
    result=run_extraction_pipeline(text,turn_id='contract-test',classification_model=label)
    assert result['classification']['status']=='completed'
    assert result['processed_information']
    for p in result['processed_information']:
        i=p['information']
        assert (i['subject'],i['context'],i['assertion'])==('self','hypothetical','statement')
        assert 'scope' not in i
    assert project_information(resolve_processed_candidates(result['processed_information']),
        turn_id='contract-test',consultation_id='server-consultation')==[]


def test_extra_scope_in_classification_response_is_rejected():
    text='저는 1인 가구입니다.'
    extraction=extract_rule_information(text,turn_id='contract-test')
    def invalid(r):
        response=label(r)
        for c in response['classifications']:c['scope']={'scope_type':'scenario','scope_id':'invented'}
        return response
    merged,result=classify_extracted_information(text,extraction,turn_id='contract-test',model=invalid)
    assert result['status']=='failed'
    assert all(i['subject']=='unknown' and i['context']=='unknown'for i in merged['information'])


def test_unchanged_evaluator_counts_missing_scope_as_context_error():
    from agent_test.profile_accuracy_v2.run import score_layer
    text='저는 1인 가구입니다.'
    result=run_extraction_pipeline(text,turn_id='v2-turn',classification_model=label)
    info=deepcopy(result['processed_information'][0]['information'])
    start=text.index(info['quote'])
    expected={**info,'span':{'start':start,'end':start+len(info['quote'])},
              'scope':{'scope_type':'scenario','scope_id':'server-owned-example'}}
    score=score_layer(result['processed_information'],{'user_input':text},
                       {'expected_candidates':[expected],'expected_usable':[]})
    assert score['context_n']==1 and score['context_correct']==0
    assert all(info[k]==expected[k] for k in ('subject','context','assertion'))
    assert score['actual'][0]['scope']=={'scope_type':'global'}
    assert 'scope' not in info  # global was evaluator default, not a persisted fact.
