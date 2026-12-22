"""Generate standalone, deterministic selection-only augmentation.
No OpenAI calls, no model predictions, no gold-question mining.
"""
from __future__ import annotations
import argparse
from collections import Counter
import hashlib
import itertools
import json
from pathlib import Path
import random
import unicodedata
from .seed_bank import STRATEGY, BRANCHES, ORDINARY, EXTRA, BOUNDARY, CONTEXT, NATURAL

SEED=48163
SOURCE_COMMIT='265fe4653cacebf26d9910c88339a5f5e3c92c26'
SPLITS=('train','dev','test')
ROUTES=('template','resolve_reference','clarify','adaptive','out_of_scope')
FAMILIES={'train':range(4),'dev':range(4,5),'test':range(5,6)}
CATALOG_IDS='general public_rate saving_recommendation savings_capacity_planning deposit_allocation product_eligibility loan_eligibility product_based_calculation policy_eligibility policy_benefit_projection product_policy_combination context_correction multi_goal_planning maintain_and_add contract_switch deposit_switch policy_switch loan_repayment loan_refinance debt_vs_savings financial_goal goal_debt_allocation goal_funding_comparison liquidity_crisis contract_maturity budget_reallocation policy_portfolio profile_update simple_calculation savings_principal deposit_allocation_calculation loan_payment_calculation cashflow_calculation net_worth_calculation debt_burden_calculation housing_gap_calculation goal_gap_calculation fixed_rate_comparison product_facts_lookup policy_facts_lookup product_lookup product_search institution_products policy_lookup policy_search info_compare existing_contract_projection loan_prepayment_calculation loan_capacity_calculation asset_projection savings_plan_comparison housing_cost_comparison multi_contract_reallocation'.split()
CAT_ORDER={t:i for i,t in enumerate(CATALOG_IDS)}
MATH=tuple(t for t in ORDINARY if t.endswith('_calculation') or t=='savings_principal')
PRODUCT=('product_lookup','product_facts_lookup','product_search','public_rate','institution_products')
POLICY=('policy_lookup','policy_facts_lookup','policy_search')
PUBLIC=PRODUCT+POLICY
# Surface variations within one family are grouped, never assigned to a different split.
STYLES={
 'train':('', '금융 상담 부탁해. ', '한 가지 궁금한 게 있어. ', '이 상황을 놓고 봐 줘. '),
 'dev':('', '상담에서 확인하고 싶은 내용이 있어. '),
 'test':('', '내가 지금 고민하는 내용이야. '),
}
JOIN={
 'train':('서로 별개의 요청이야. ', '각 항목은 독립적으로 확인해 줘. ', '아래는 서로 다른 상황에 관한 질문이야. ', '관련 없는 문의도 같이 할게. '),
 'dev':('다음 문의는 서로 연관된 계획이 아니라 각각 확인할 내용이야. ',),
 'test':('한 상담에서 여러 가지를 물어볼게. 각 항목은 별개의 상황이야. ',),
}

def normalized(q):
    return ''.join(c for c in unicodedata.normalize('NFKC',q).lower() if unicodedata.category(c)[0] in 'LN')

def dump(path, obj):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(obj,ensure_ascii=False,indent=2,allow_nan=False)+'\n',encoding='utf-8')

def render(stem,rng):
    a=rng.choice([17,23,31,37,43,48,56,62,73,85,96,120,135,160])
    b=rng.choice([218,253,286,340,495,680,925,1320,1680,2300,3750,5800,8600,12100])
    m=rng.choice([9,11,15,18,21,27,30,36,42,48])
    return stem.format(a=a,b=b,m=m)

def ids(row):
    return [x['template_id'] for x in row['output']['selections']]

def stable_rng(*parts):
    raw='|'.join(map(str,(SEED,*parts)))
    return random.Random(int(hashlib.sha256(raw.encode()).hexdigest()[:16],16))

def coverage(rows):
    return {'n':len(rows),'routes':dict(Counter(r['output']['route'] for r in rows)),
            'cardinality':dict(sorted(Counter(str(len(ids(r))) for r in rows).items())),
            'kinds':dict(sorted(Counter(r['kind'] for r in rows).items())),
            'labels':dict(sorted(Counter(t for r in rows for t in ids(r)).items())),
            'strategies':{t:sum(t in ids(r) for r in rows) for t in STRATEGY}}

def validate(rows_by_split, provenance):
    seen_q=set();seen_id=set();families={}
    for split,rows in rows_by_split.items():
        assert rows
        for row in rows:
            assert set(row)=={'id','group_id','kind','input','output'}
            assert set(row['input'])=={'question','recent'}
            assert set(row['output'])=={'route','selections'}
            assert all(set(x)=={'template_id'} for x in row['output']['selections'])
            sel=ids(row);route=row['output']['route'];q=normalized(row['input']['question'])
            assert route in ROUTES and ((route=='template')==bool(sel))
            assert 0<=len(sel)<=4 and len(set(sel))==len(sel)
            assert set(sel)<=set(CATALOG_IDS) and sum(t in STRATEGY for t in sel)<=1
            assert 'product_policy_combination' not in sel
            assert q and q not in seen_q and row['id'] not in seen_id
            assert families.setdefault(row['group_id'],split)==split
            assert all(set(m)=={'role','content'} and m['role']=='user' for m in row['input']['recent'])
            seen_q.add(q);seen_id.add(row['id'])
            p=provenance[row['id']]
            if p.get('scoped_extras'):
                assert p['strategy'] in sel
                assert set(sel)=={p['strategy'],*(x['template_id'] for x in p['scoped_extras'])}
                for x in p['scoped_extras']:
                    assert x['template_id'] in BRANCHES[p['strategy']][x['branch_label']]
                    assert x['quote'] in row['input']['question']
                    assert x['quote'].startswith(x['branch_label']+'인 경우에만 ')
    assert set(provenance)==seen_id
    for split,rows in rows_by_split.items():
        c=coverage(rows)
        assert all(c['strategies'].values()),split
        assert all(c['cardinality'].get(str(i),0)>0 for i in range(5)),split
    return True

def generate():
    rows={s:[] for s in SPLITS};prov={};seen=set();skipped=Counter()
    def add(split,kind,family,q,labels=(),route='template',recent=None,**meta):
        q=q.strip(); norm=normalized(q)
        if norm in seen:
            skipped[split]+=1;return False
        seen.add(norm)
        rid=f'SELV2-{split}-{len(rows[split])+1:05d}'
        labels=sorted(labels,key=CAT_ORDER.__getitem__)
        row={'id':rid,'group_id':f'selv2:{split}:{family}','kind':kind,
             'input':{'question':q,'recent':recent or []},
             'output':{'route':route,'selections':[{'template_id':t} for t in labels]}}
        rows[split].append(row);prov[rid]={'split':split,'family':family,**meta};return True
    # Every strategy: independent train and new dev/test wording families.
    for split in SPLITS:
        for tid,stems in STRATEGY.items():
            for i in FAMILIES[split]:
                for v,style in enumerate(STYLES[split]):
                    q=style+render(stems[i],stable_rng(split,tid,i,v))
                    add(split,'v2_strategy',f'strategy:{tid}:{i}',q,[tid],strategy=tid)
    # All 128 explicitly allowed branch/extra pairs in every split.
    # Internal branches only annotate audit sidecar; never enter model input or target.
    for split in SPLITS:
        family_indexes=list(FAMILIES[split])
        for tid,branches in BRANCHES.items():
            for bi,(branch,allowed) in enumerate(branches.items()):
                for ei,extra in enumerate(allowed):
                    for v in range(2 if split=='train' else 1):
                        i=family_indexes[(bi+ei+v)%len(family_indexes)]
                        base=render(STRATEGY[tid][i],stable_rng(split,tid,branch,extra,v))
                        clause=branch+'인 경우에만 '+EXTRA[extra][i]+'.'
                        q=base+'\n'+clause
                        add(split,'v2_scoped_extra',f'branch:{tid}:{bi}:{extra}:{i}',q,[tid,extra],strategy=tid,
                            scoped_extras=[{'branch_label':branch,'template_id':extra,'quote':clause}])
            # Multi-extra scenarios: all choices distinct, each scoped to a valid branch.
            options=[(br,t) for br,allowed in branches.items() for t in allowed]
            if not options:continue
            for count in (2,3):
                combos=[c for c in itertools.combinations(options,count) if len({t for _,t in c})==count]
                # Prefer different branch conditions, where possible.
                rng=stable_rng('scoped-combo',tid,count);rng.shuffle(combos)
                combos.sort(key=lambda c:len({b for b,_ in c})<2)
                # Partition the actual branch/ID combinations; never share a combo across splits.
                n=10 if split=='train' else 3
                start={'train':0,'dev':10,'test':13}[split]
                for j,combo in enumerate(combos[start:start+n]):
                    i=family_indexes[j%len(family_indexes)]
                    base=render(STRATEGY[tid][i],stable_rng(split,tid,count,j))
                    scopes=[{'branch_label':br,'template_id':t,'quote':br+'인 경우에만 '+EXTRA[t][i]+'.'} for br,t in combo]
                    q=base+'\n'+'\n'.join(x['quote'] for x in scopes)
                    add(split,'v2_scoped_multi',f'scopedmulti:{tid}:{count}:{start+j}',q,[tid]+[x['template_id'] for x in scopes],strategy=tid,scoped_extras=scopes)
    # Multi-purpose ordinary requests. Independent numeric situations + distinct public domains.
    # Label sets are disjoint between the new train/dev/test partitions.
    for count,ntrain in [(2,65),(3,75),(4,85)]:
        combos=[]
        for combo in itertools.combinations(ORDINARY,count):
            if not set(combo)&set(MATH) or not set(combo)&set(PUBLIC):continue
            if len(set(combo)&set(PRODUCT))>1 or len(set(combo)&set(POLICY))>1:continue
            combos.append(combo)
        stable_rng('ordinary-combo',count).shuffle(combos)
        # 2-way pool is 10x8=80; use the actual pool size and reserve dev/test sets.
        hold=12 if count==2 else 18
        ntrain=min(ntrain,len(combos)-2*hold)
        cursor=0
        for split,n in [('train',ntrain),('dev',hold),('test',hold)]:
            for j,combo in enumerate(combos[cursor:cursor+n],start=cursor):
                for v in range(3 if split=='train' else 1):
                    rng=stable_rng(split,'ordinary',count,j,v)
                    i=list(FAMILIES[split])[(j+v)%len(FAMILIES[split])]
                    order=list(combo);rng.shuffle(order)
                    parts=[render(ORDINARY[t][i],rng) for t in order]
                    prefix=JOIN[split][v%len(JOIN[split])]
                    q=prefix+'\n'+'\n'.join(f'{k+1}) {part}' for k,part in enumerate(parts))
                    add(split,'v2_independent_multi',f'multi:{count}:{j}',q,combo,components=list(combo))
            cursor+=n
    # Boundary cases and existing context input, with no extra field in the model contract.
    for split in SPLITS:
        i=SPLITS.index(split)
        for j,(label,*stems) in enumerate(BOUNDARY):
            for v,style in enumerate(STYLES[split]):
                q=style+render(stems[i],stable_rng(split,'boundary',j,v))
                add(split,'v2_boundary',f'boundary:{label}:{j}',q,[] if label in ROUTES else [label],label if label in ROUTES else 'template')
        for j,(label,context,*stems) in enumerate(CONTEXT):
            for v,style in enumerate(STYLES[split]):
                rng=stable_rng(split,'context',j,v)
                # Different prior strategy phrasing by split. For historical lookups,
                # the context is generic and does not give the gold ID or answer.
                if label in STRATEGY: prior=render(STRATEGY[label][list(FAMILIES[split])[0]],rng)
                else: prior=({'train':'지난 상담 이야기야. ','dev':'앞서 이야기했던 내용이야. ','test':'이전 대화를 떠올리고 있어. '}[split]+context)
                q=style+render(stems[i],rng)
                add(split,'v2_context',f'context:{label}:{j}',q,[label],recent=[{'role':'user','content':prior}])
    for split,items in NATURAL.items():
        for j,(labels,stem) in enumerate(items):
            for v,style in enumerate(STYLES[split]):
                q=style+render(stem,stable_rng(split,'natural',j,v))
                add(split,'v2_natural_boundary' if len(labels)==1 else 'v2_natural_multi',f'natural:{j}',q,labels)
    validate(rows,prov)
    return rows,prov,dict(skipped)

def main():
    p=argparse.ArgumentParser();p.add_argument('--out',type=Path,default=Path(__file__).resolve().parent/'augmentation');a=p.parse_args()
    rows,prov,skipped=generate();a.out.mkdir(parents=True,exist_ok=True)
    for split,items in rows.items():dump(a.out/f'{split}.json',items)
    dump(a.out/'provenance.json',prov)
    audit={'source_commit':SOURCE_COMMIT,'seed':SEED,'synthetic':True,'training_input_fields':['question','recent'],
           'output_contract':['route','selections[].template_id'],'skipped_duplicate_candidates':skipped,
           'splits':{s:coverage(r) for s,r in rows.items()},
           'scope_note':'Branch labels are natural-language conditions only; provenance sidecar never used as model input.'}
    dump(a.out/'audit.json',audit)
    print(json.dumps({s:{'n':len(r),'cardinality':coverage(r)['cardinality'],'kinds':coverage(r)['kinds']} for s,r in rows.items()},indent=2))
if __name__=='__main__':main()
