"""Deterministic extra 3/4-way independent requests and recent-only follow-ups.
Source components never cross their existing split. These are synthetic diagnostics,
not independent human-labeled evidence. Original datasets remain unchanged.
"""
from pathlib import Path
import random
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from engine.primary_data import read_json, write_json, load_catalog, ids, canonical_output, validate_rows, check_isolation, hash_file, coverage

ROOT=Path(__file__).resolve().parents[1]/'data'
# Distinct intents, deliberately avoiding duplicate strategy or dependent subtask.
COMBOS = {
 'train': [
 ('savings_principal','net_worth_calculation','policy_lookup'),
 ('debt_burden_calculation','goal_gap_calculation','institution_products'),
 ('housing_gap_calculation','policy_facts_lookup','savings_principal'),
 ('simple_calculation','net_worth_calculation','product_lookup'),
 ('cashflow_calculation','loan_payment_calculation','policy_search'),
 ('deposit_allocation_calculation','debt_burden_calculation','policy_lookup','product_search'),
 ('savings_principal','housing_gap_calculation','product_facts_lookup','policy_facts_lookup'),
 ('goal_gap_calculation','cashflow_calculation','institution_products','policy_search'),
 ('fixed_rate_comparison','net_worth_calculation','policy_lookup'),
 ('housing_cost_comparison','product_facts_lookup','policy_search'),
 ('loan_refinance','policy_lookup','savings_principal'),
 ('contract_maturity','debt_burden_calculation','policy_facts_lookup')],
 'dev': [
 ('net_worth_calculation','housing_gap_calculation','policy_search'),
 ('savings_principal','debt_burden_calculation','institution_products','policy_lookup'),
 ('loan_payment_calculation','goal_gap_calculation','product_facts_lookup'),
 ('deposit_switch','policy_search','debt_burden_calculation'),
 ('goal_debt_allocation','product_lookup','policy_facts_lookup'),
 ('cashflow_calculation','deposit_allocation_calculation','product_lookup','policy_facts_lookup')],
 'test': [
 ('deposit_allocation_calculation','loan_payment_calculation','policy_lookup'),
 ('net_worth_calculation','goal_gap_calculation','product_facts_lookup','policy_search'),
 ('savings_principal','debt_burden_calculation','policy_facts_lookup','institution_products'),
 ('simple_calculation','housing_gap_calculation','policy_lookup'),
 ('fixed_rate_comparison','policy_search','debt_burden_calculation'),
 ('contract_switch','policy_facts_lookup','housing_gap_calculation'),
 ('loan_repayment','product_lookup','policy_search','goal_gap_calculation'),
 ('housing_cost_comparison','policy_facts_lookup','savings_principal','institution_products')]
}
# The request itself explicitly states a new purpose, so dropping active metadata is valid.
# Keep the same source split and grouping. Modify the wording by adding a natural reference cue.
NEW_INTENTS = {'product_based_calculation','product_eligibility','policy_benefit_projection','product_lookup','policy_lookup'}


def build():
    cat,_=load_catalog(ROOT/'catalog.json',ROOT/'selection_instructions.txt')
    source={s:read_json(ROOT/f'{s}.json') for s in COMBOS}
    extensions={}; provenance={}; rnd=random.Random(4317)
    for split,combos in COMBOS.items():
        rows=source[split]; new=[]; prov={}; n=0
        buckets={t['id']:[r for r in rows if ids(r['output'])=={t['id']} and r['kind'] in ('single','strategy') and not r['input'].get('recent')] for t in cat['templates']}
        for combo in combos:
            for variation in range(3 if split=='train' else 2):
                n+=1;parts=[rnd.choice(buckets[t]) for t in combo]
                # Korean: independent requests; each should be handled separately.
                question='\uc11c\ub85c \ubcc4\uac1c\uc778 \uc694\uccad\uc774\uc5d0\uc694. '+ '\n\ubcc4\ub3c4 \uc694\uccad: '.join(p['input']['question'] for p in parts)
                row={'id':f'COMP-{split}-{n:03d}','group_id':f'comp-{split}-{(n-1)//(3 if split=="train" else 2):03d}', 'kind':'composition_extension','input':{'question':question,'recent':[]},'output':canonical_output({'route':'template','selections':[{'template_id':t} for t in combo]},cat)}
                new.append(row);prov[row['id']]=[p['id'] for p in parts]
        # Do not recycle the same question verbatim; restrict to explicit independent new intents.
        candidates=[r for r in rows if r['input'].get('active_consultation') and len(ids(r['output']))==1 and ids(r['output'])<=NEW_INTENTS]
        chosen=set()
        for r in candidates:
            label=next(iter(ids(r['output'])))
            if label in chosen:continue
            # The recent turn contains the target category. No fabricated recall results.
            chosen.add(label);n+=1
            inp={'question':'\ucc38\uace0\ub85c, '+r['input']['question'],'recent':r['input']['recent']}
            item={'id':f'COMP-{split}-{n:03d}','group_id':r['group_id'],'kind':'recent_only_extension','input':inp,'output':r['output']}
            new.append(item);prov[item['id']]=[r['id']]
        validate_rows(new,cat); extensions[split]=new;provenance[split]=prov
    protected=set(read_json(ROOT/'protected_fingerprints.json')['hashes'])
    check_isolation({s:source[s]+extensions[s] for s in source},protected)
    manifest={'generator':'build_composition_extension.py','source_partition_only':True,'splits':{},'provenance':provenance}
    for s,rows in extensions.items():
        p=ROOT/f'composition_{s}.json';write_json(p,rows);manifest['splits'][s]={'rows':len(rows),'sha256':hash_file(p),'source_sha256':hash_file(ROOT/f'{s}.json'),'coverage':coverage(rows,cat)}
    write_json(ROOT/'composition_manifest.json',manifest)
    return {s:len(v) for s,v in extensions.items()}

if __name__=='__main__': print(build())
