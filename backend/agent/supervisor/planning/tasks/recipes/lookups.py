"""Public fact retrieval, explicitly not personal eligibility or Fund."""
from agent.supervisor.planning.tasks.lookup_catalog import LOOKUPS,parse_lookup

def recipe_lookup(b,tid,question,facts,v,term,h,amount,name,monthly,context,ctext):
    scoped = (facts.get('lookup_scope') or {}).get('value') == question
    parsed=parse_lookup(question, scoped=scoped, template_id=tid);spec=LOOKUPS[tid]
    if not parsed or parsed[0]!=tid:
        b.extra['control_action']='explicit_public_lookup_target_required';return
    data=parsed[1];target=data['lookup_name']['value'];fields=data['lookup_fields']['value']
    targets=[{'kind':spec.agent+'_name','name':target}]
    ids=data.get('lookup_policy_ids',{}).get('value')
    if ids:
        # Keep every ID distinct, including same-agency records. Search rechecks
        # the live graph and returns only evidence tied to each requested ID.
        if len(ids)>10:
            b.extra['control_action']='explicit_public_lookup_target_required'
            return
        targets=[{'kind':'policy_id','id':pid} for pid in ids]
        fields=list(dict.fromkeys(['policy_name',*fields]))
    b.task('public_facts',spec.agent,f'공개 카탈로그의 {target} 대상 요청 필드만 사실 조회. 실제 개인 계약·개인 자격·적용금리 보장 금지.',spec={'mode':'facts','targets':targets,'fact_fields':fields})
    b.checks+=['카탈로그 공개 사실과 개인 약정/수혜 자격 분리','조회 실패를 조건 없음으로 바꾸지 않음','명시하지 않은 금융계산 수행 금지']
