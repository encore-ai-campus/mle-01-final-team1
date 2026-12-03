"""검증된 최종 답변을 UI/터미널 응답으로 변환한다. DB 쓰기나 LLM 없음."""
from __future__ import annotations
from copy import deepcopy
from urllib.parse import urlsplit
from agent.node_agents.final_advice_agent.tools.result_resolver import resolve_state
from .dashboard_builder import build_dashboard
from .review_common import obj,rows
import re


def public_warnings(values):
    # Internal diagnostic identifiers remain available in validated advice / execution logs.
    return list(dict.fromkeys(w for w in values if isinstance(w,str) and w.strip() and not re.fullmatch(r"[A-Z][A-Z0-9_]+(?::[^\n]*)?",w.strip())))


def _url(value):
    if not isinstance(value,str) or len(value)>2048 or any(ord(c)<32 or c.isspace() for c in value): return None
    try:
        u=urlsplit(value)
        return value if u.scheme in ('http','https') and u.hostname and u.username is None and u.password is None else None
    except ValueError: return None


def render_response(state,*,general=False):
    advice=state.get('final_advice')
    if not isinstance(advice,dict) or advice.get('validation')!='passed':
        raise ValueError('ADVICE_NOT_VALIDATED')
    resolved=resolve_state(state,general=general)
    from agent.partial_fund_phase3 import mark_partial_omissions
    from .consultation_presentation_phase3 import enrich_response
    mark_partial_omissions(resolved)
    requested=[]; metrics=[]; comparisons=[]
    for section in advice['sections']:
        requested.extend(rows(section.get('candidate_refs'))); metrics.extend(rows(section.get('metrics')))
        if isinstance(section.get('comparison'),dict):
            cmp=section['comparison']; comparisons.append(deepcopy(cmp))
            for group in rows(cmp.get('groups')):
                requested.extend(c['candidate_ref'] for c in rows(group.get('columns')) if isinstance(c.get('candidate_ref'),dict))
    cards=[]
    for item in resolved.items.values():
        if item['kind']!='C' or item['payload'] not in requested: continue
        c=item['internal']['candidate']; p=item['payload']; source=item['internal']['source']; elig=obj(c.get('eligibility'))
        # Preserve original conditions and display-ready attributes, not arbitrary source fields.
        card={'ref':deepcopy(p),'scenario_id':source['scenario_id'],'agent':item['internal']['agent'],
              'name':c['name'],'institution_name':c.get('institution_name') or obj(c.get('key_attributes')).get('institution_name'),'category':c.get('product_type') or c.get('policy_category'),
              'eligibility':deepcopy(elig),'availability':c.get('availability'),'as_of':c.get('as_of'),
              'summary_reason':c.get('summary_reason'),'key_attributes':deepcopy(c.get('key_attributes',{})),
              'evidence_refs':deepcopy(c['evidence_refs'])}
        for k in ('official_url','application_url'):
            url=_url(c.get(k))
            if url: card[k]=url
        cards.append(card)
    dashboard=build_dashboard(resolved,metrics)
    warnings=public_warnings(advice['warnings'])
    answer='\n\n'.join([advice['summary'],*[s['title']+'\n'+s['body'] for s in advice['sections']],
                            *(['주의사항\n'+'\n'.join('- '+w for w in warnings)] if warnings else [])])
    response={'schema_version':'consultation.v1','advice_id':advice['advice_id'],'answer':answer,
            'summary':advice['summary'],'sections':deepcopy(advice['sections']),'warnings':warnings,
            'candidate_cards':cards,'comparisons':comparisons,'dashboard':dashboard}
    return enrich_response(state,resolved,response)
