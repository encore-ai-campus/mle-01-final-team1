"""v37 isolated fan-out tests. No API, DB, LangGraph or network required.
Run via unittest discover inside backend, plus the integration test below.
"""
from copy import deepcopy
import unittest
from agent.candidates.fanout import (
    SOURCE, SCOPE, PREFIX, prepare_draft, inherit_scope, normalize_families, validate_inherited_families,
    validate_candidate_plan, expand_ready, project_candidate_input, scope_issues,
)


def recommendation(tid='search', scenario=None, limit=3):
    return {'task_id':tid,'agent':'product','objective':'상품 검색','scenario_id':scenario,
            'depends_on':[],'search_spec':{'mode':'recommendations','requested_limit':limit,'product_types':['deposit']},
            'candidate_limit':limit,'status':'completed','run_id':f'{tid}_r'}


def template(tid='analysis', parent='search', scenario=None):
    return {'task_id':tid,'agent':'fund','objective':'후보의 독립 재무 분석','scenario_id':scenario,
            'depends_on':[parent],SOURCE:parent,'status':'pending','run_id':None}


def candidate(i):
    return {'candidate_id':f'c{i}','name':f'예금 {i}','product_id':f'p{i}','product_type':'deposit',
            'selected_rate_option_id':f'option{i}','evidence_refs':[f'ref{i}'],'eligibility':{'status':'needs_check'},
            'availability':'unknown','key_attributes':{'rate_options':[]}}


def search_output(task, revision=1, count=3):
    return {'task_id':task['task_id'],'run_id':task['run_id'],'plan_revision':revision,
            'scenario_id':task['scenario_id'],'status':'completed','summary':'검색 완료',
            'data':{'mode':'recommendations','candidates':[candidate(i) for i in range(count)],'facts':[],
                    'search_meta':{'outcome':'found' if count else 'no_match','candidate_limit':task['candidate_limit'],'selected_count':count}},
            'evidence_refs':[f'ref{i}' for i in range(count)],'warnings':[],'needed_fields':[]}


def current(out, task, revision):
    return isinstance(out,dict) and all(out.get(k)==task.get(k) for k in ('task_id','run_id','scenario_id')) and out.get('plan_revision')==revision


def validate(plan, scenario):
    validate_candidate_plan(plan,12)


def expand(plan, results, reviews=None, scenario=None, issue=lambda task,out:None):
    return expand_ready(plan,results,reviews or {},scenario,current_result=current,candidate_issue=issue,validate=validate)


def child_tasks(plan): return [t for t in plan['tasks'] if t.get(SCOPE)]


def output_for(task, ref=None):
    scope=task[SCOPE]; expected=f"{scope['source_task_id']}/{scope['source_run_id']}/{scope['candidate_id']}"
    ref=ref or expected
    return {'data':{'calculations':[{'candidate_refs':[ref],'provenance':[{'candidate_ref':ref,'rate_option_id':scope['rate_option_id']}]}],
                    'metrics':[{'candidate_ref':ref,'candidate_refs':[ref]}]}}


class IndependentTasks(unittest.TestCase):
    def setUp(self):
        self.parent=recommendation();self.template=template()
        self.plan={'revision':1,'tasks':[self.parent,self.template]}
        self.results={'search':search_output(self.parent)}

    def materialize(self): return expand(self.plan,self.results)

    def test_three_unique_children_same_revision_and_search_identity(self):
        old=deepcopy(self.results); plan,results,reviews,events=self.materialize();children=child_tasks(plan)
        self.assertEqual(len(children),3);self.assertEqual(len({t['task_id'] for t in children}),3)
        self.assertEqual(plan['revision'],1);self.assertEqual(results,old);self.assertEqual(self.results,old)
        self.assertEqual(plan['tasks'][0],self.parent);self.assertEqual(events[0]['replaced_task_ids'],['analysis'])
        self.assertEqual([t[SCOPE]['candidate_id'] for t in children],['c0','c1','c2'])
        self.assertTrue(all(t['status']=='pending' and t['run_id'] is None for t in children))
        self.assertNotIn('analysis',{t['task_id'] for t in plan['tasks']})

    def test_projection_isolated_copy_and_evidence(self):
        plan,results,_,_=self.materialize();original=deepcopy(results)
        for t in child_tasks(plan):
            s=t[SCOPE];payload=project_candidate_input(t,results,1)
            self.assertEqual([c['candidate_id'] for c in payload['search']['data']['candidates']],[s['candidate_id']])
            self.assertEqual(payload['search']['evidence_refs'],[f"ref{s['candidate_id'][1:]}"])
            self.assertEqual(payload['search']['data']['search_meta']['selected_count'],1)
            payload['search']['data']['candidates'][0]['name']='changed'
            self.assertEqual(results,original)
            self.assertFalse(scope_issues(t,results,output_for(t),1))
            self.assertTrue(scope_issues(t,results,output_for(t,'search/search_r/another'),1))
        self.assertEqual(self.results,original)

    def test_one_failure_does_not_change_siblings_or_expand_again(self):
        plan,results,_,_=self.materialize();children=child_tasks(plan)
        for i,t in enumerate(children):
            t.update(status='failed' if i==1 else 'completed',run_id=f'fund_r{i}')
            results[t['task_id']]={'status':t['status'],'run_id':t['run_id']}
        reviews={children[0]['task_id']:{'target_run_id':'fund_r0'}}
        rerun,kept,kept_reviews,events=expand(plan,results,reviews)
        self.assertEqual(events,[]);self.assertEqual(rerun,plan);self.assertEqual(kept,results);self.assertEqual(kept_reviews,reviews)

    def test_source_rerun_invalidates_all_old_children_no_stale_references(self):
        plan,results,_,_=self.materialize();children=child_tasks(plan)
        old=deepcopy(children[0]);old_ids={t['task_id'] for t in children}
        for i,t in enumerate(children):
            t.update(status='completed',run_id=f'fund_r{i}');results[t['task_id']]={'run_id':t['run_id']}
        reviews={tid:{'target_run_id':'old'} for tid in old_ids}
        parent=plan['tasks'][0];parent['run_id']='new_search_run';results['search']=search_output(parent,count=2)
        new,kept,checks,events=expand(plan,results,reviews)
        self.assertEqual(len(child_tasks(new)),2);self.assertEqual(set(kept),{'search'});self.assertEqual(checks,{})
        self.assertEqual(set(events[0]['replaced_task_ids']),old_ids)
        self.assertTrue(all(t[SCOPE]['source_run_id']=='new_search_run' and t['status']=='pending' for t in child_tasks(new)))
        with self.assertRaises(ValueError):project_candidate_input(old,kept,1)

    def test_revision_change_and_wrong_option_rejected(self):
        plan,results,_,_=self.materialize();t=child_tasks(plan)[0]
        with self.assertRaises(ValueError):project_candidate_input(t,results,2)
        wrong=deepcopy(results);wrong['search']['data']['candidates'][0]['selected_rate_option_id']='wrong'
        with self.assertRaises(ValueError):project_candidate_input(t,wrong,1)
        bad=output_for(t);bad['data']['calculations'][0]['provenance'][0]['rate_option_id']='wrong'
        self.assertTrue(scope_issues(t,results,bad,1))
        bad=output_for(t);bad['data']['calculations'][0]['provenance']=[]
        self.assertTrue(scope_issues(t,results,bad,1))

    def test_malformed_option_isolated_to_one_child(self):
        self.results['search']['data']['candidates'][1]['selected_rate_option_id']=123
        plan,results,_,_=self.materialize();children=child_tasks(plan)
        self.assertEqual(len(children),3)
        self.assertEqual(len(project_candidate_input(children[0],results,1)['search']['data']['candidates']),1)
        with self.assertRaises(ValueError):project_candidate_input(children[1],results,1)
        self.assertEqual(len(project_candidate_input(children[2],results,1)['search']['data']['candidates']),1)

    def test_no_match_does_not_create_fake_child(self):
        self.results['search']=search_output(self.parent,count=0)
        plan,results,_,events=self.materialize();self.assertFalse(child_tasks(plan))
        self.assertEqual(plan['tasks'][-1]['status'],'skipped');self.assertIsNone(plan['tasks'][-1]['run_id'])
        self.assertEqual(events[0]['status'],'no_candidates')
        self.assertEqual(expand(plan,results)[-1],[])

    def test_failed_or_stale_source_not_expanded(self):
        self.results['search']['status']='failed';self.assertFalse(child_tasks(self.materialize()[0]))
        self.results['search']=search_output(self.parent,revision=2);self.assertFalse(child_tasks(self.materialize()[0]))
        self.results['search']=search_output(self.parent);self.assertFalse(child_tasks(expand(self.plan,self.results,issue=lambda t,o:'bad')[0]))

    def test_scope_across_scenarios_rejected_and_independent_branches(self):
        a=recommendation('a','A',2);b=recommendation('b','B',2)
        ta=template('fa','a','A');tb=template('fb','b','B')
        plan={'revision':1,'tasks':[a,b,ta,tb]};results={'a':search_output(a,count=2),'b':search_output(b,count=2)}
        expanded,results,_,_=expand(plan,results)
        for t in child_tasks(expanded):
            source=t[SOURCE];other='b' if source=='a' else 'a'
            with self.assertRaises(ValueError):project_candidate_input(t,results,1)  # sibling source must not pass
            projected=project_candidate_input(t,{source:results[source]},1)
            self.assertEqual(set(projected),{source});self.assertEqual(projected[source]['scenario_id'],t['scenario_id'])
            with self.assertRaises(ValueError):project_candidate_input(t,{source:results[other]},1)
        with self.assertRaises(ValueError):validate({'revision':1,'tasks':[a,b,dict(ta,scenario_id='B')]},None)

    def test_reservation_bound_and_nonterminal_rejected(self):
        parents=[recommendation(f's{i}') for i in range(4)];templates=[template(f'f{i}',f's{i}') for i in range(4)]
        with self.assertRaises(ValueError):validate({'revision':1,'tasks':parents+templates},None) # 4+12
        next_task={'task_id':'next','agent':'fund','objective':'combine','scenario_id':None,'depends_on':['analysis']}
        with self.assertRaises(ValueError):validate({'revision':1,'tasks':[self.parent,self.template,next_task]},None)
        other=recommendation('other');bad=dict(self.template,depends_on=['search','other'])
        with self.assertRaises(ValueError):validate({'revision':1,'tasks':[self.parent,other,bad]},None)

    def test_forged_ids_and_partial_family_reissue_rejected(self):
        plan,_,_,_=self.materialize();children=child_tasks(plan);previous={t['task_id']:t for t in plan['tasks']}
        drafts=[]
        for t in children:
            raw={k:v for k,v in t.items() if k not in (SCOPE,'run_id','status')};clean=deepcopy(raw)
            inherit_scope(raw,clean,previous);self.assertEqual(clean[SCOPE],t[SCOPE]);drafts.append(clean)
        validate_inherited_families(drafts,previous)
        with self.assertRaises(ValueError):validate_inherited_families(drafts[:1],previous)
        with self.assertRaises(ValueError):inherit_scope({**drafts[0]},deepcopy(drafts[0]),previous)
        forged={**drafts[0],'task_id':PREFIX+'fake'};forged.pop(SCOPE)
        with self.assertRaises(ValueError):inherit_scope(forged,deepcopy(forged),previous)
        changed={k:v for k,v in drafts[0].items() if k!=SCOPE};changed['objective']='different'
        with self.assertRaises(ValueError):inherit_scope(changed,deepcopy(changed),previous)

    def test_edited_or_partial_family_becomes_its_template_again(self):
        # Eval #6: a replan resubmitted issued children with changes, failing the whole plan.
        plan,_,_,_=self.materialize();children=child_tasks(plan);previous={t['task_id']:t for t in plan['tasks']}
        raws=[{k:v for k,v in t.items() if k not in (SCOPE,'run_id','status')} for t in children]
        self.assertEqual(normalize_families([self.parent,*raws],previous),[self.parent,*raws])  # exact family kept
        edited=[{**raws[0],'objective':'후보의 독립 재무 분석 (재시도)'},*raws[1:]]
        for submitted in (edited, raws[:1]):
            out=normalize_families([self.parent,*submitted],previous)
            self.assertEqual([t['task_id'] for t in out],['search','analysis'])
            self.assertEqual(out[1][SOURCE],'search');self.assertNotIn(SCOPE,out[1])
        self.assertEqual(normalize_families([self.parent,*edited],previous)[1]['objective'],'후보의 독립 재무 분석 (재시도)')
        forged={**raws[0],'task_id':PREFIX+'fake'}  # unknown IDs are still refused later
        self.assertIn(forged,normalize_families([forged],previous))

    def test_advanced_candidate_compare_inference_preserves_strategy_combination(self):
        raw=deepcopy(self.plan);raw['tasks'][1].pop(SOURCE)
        self.assertEqual(prepare_draft(raw,{'analysis_mode':'candidate_compare'},None)['tasks'][1][SOURCE],'search')
        self.assertNotIn(SOURCE,prepare_draft(raw,{'analysis_mode':'strategy_compare'},None)['tasks'][1])
        self.assertNotIn(SOURCE,raw['tasks'][1])


if __name__=='__main__':unittest.main()
