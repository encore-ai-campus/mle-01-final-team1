"""Held-out primary-only projection of the repository's official gold oracles."""
from pathlib import Path
from .primary_data import read_json, compact, fnv, fingerprint, validate_decision, primary_input, canonical_output, equivalent


def load_official(data,cat):
    data=Path(data);source=read_json(data/'official_primary_source.json')
    if fnv(compact(source['rows']))!=source['projection_fnv']:
        raise ValueError('Official gold projection fingerprint mismatch')
    protected=set(read_json(data/'protected_fingerprints.json')['hashes'])
    if {fingerprint(r['input']['question']) for r in source['rows']}!=protected or len(source['rows'])!=len(protected):
        raise ValueError('Official protected questions differ')
    out=[];skipped=[]
    for r in source['rows']:
        primary_input(r['input'],cat,include_catalog=False)
        choices=[];errors=[]
        for route in r['routes']:
            for alternative in r['selection_sets']:
                # The primary wire never includes @branch. Do not repair repeated base IDs.
                ids=[x.split('@',1)[0] for x in alternative]
                raw={'route':route,'selections':[{'template_id':x} for x in ids]}
                try: value=canonical_output(validate_decision(raw,cat),cat)
                except ValueError as e:errors.append(str(e));continue
                if not any(equivalent(value,old) for old in choices):choices.append(value)
        if not choices or errors:
            # Never quietly score an incompatible or partially projected oracle.
            skipped.append({'id':r['id'],'reason':errors or ['NO_COMPATIBLE_ORACLE']});continue
        out.append({'id':r['id'],'group_id':r['id'],'kind':'official_review_required' if r['review_required'] else 'official',
                    'input':r['input'],'output':choices[0],'accepted_outputs':choices})
    return out,{'source_commit':source['source_commit'],'questions_blob':source['questions_blob'],'answers_blob':source['answers_blob'],
                'source_n':len(source['rows']),'evaluated_n':len(out),'skipped':skipped,
                'multiple_accepted':sum(len(r['accepted_outputs'])>1 for r in out),
                'review_required':sum(r['review_required'] for r in source['rows']),
                'memory_fixture_not_projected':[r['id'] for r in source['rows'] if r['fixture_memory']],
                'known_oracle_review':['SUP-FULL-V8-51: original oracle only policy_benefit_projection, whereas current selection instructions may also call for policy_eligibility; kept as-is.'],
                'scope':'forced isolated primary inference, not E2E; downstream memory/profile facts omitted; @branch projected to base ID; original oracle not re-labeled'}
