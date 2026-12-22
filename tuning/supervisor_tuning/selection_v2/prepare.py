from .build_dataset import generate,validate,CATALOG_IDS,coverage as new_coverage,SPLITS,SOURCE_COMMIT,BRANCHES
BASE_SHA={
    "train":("06f01001810eadd71a61be591fb0a03665653eb1b793fcb10d2af4ad544f3aff","dd719e5723259cafaabe2684f819d459959792d26a4c59866552d2e34426ef9c"),
    "dev":("0b25b34ade1735532391cf9a9b66f766c3600d6cc08e50e5fb2fa451c2ce86aa","6fac7c3a422db9356463653aa88ce049de040a8345e06843bddf40524c3ad2c6"),
    "test":("3e3861e2b53d1da577ed2c94021dc508d239f3d11e2cc6e7fe16f63822f1460f","a4df8ce4c11ba914c6041ca4d7690b17fa9182b6da18cb8d55d69243e5805961"),
}


def source_contract(source):
    from engine import primary_data as p
    data=source/'data'
    cat,prompt=p.load_catalog(data/'catalog.json',data/'selection_instructions.txt')
    if [x['id'] for x in cat['templates']]!=CATALOG_IDS or set(cat['strategy_ids'])!=set(BRANCHES):
        raise ValueError('Catalogue differs from the reviewed 53-ID/15-strategy contract; review the seed bank before proceeding.')
    # A changed definition or prompt can invalidate gold semantics even if IDs match.
    if p.fnv(p.compact(cat['templates']))!='49753c07' or p.fnv(prompt)!='7472a441':
        raise ValueError('Catalogue/prompt semantics changed from the reviewed snapshot; review labels before proceeding.')
    if p.routing_schema(cat)!=p.read_json(data/'routing_schema.json'):
        raise ValueError('Original routing schema mismatch')
    manifest=p.read_json(data/'dataset_manifest.json')
    comp_manifest=p.read_json(data/'composition_manifest.json')
    core={};extras={}
    for s in SPLITS:
        file=data/f'{s}.json';comp=data/f'composition_{s}.json'
        if (p.hash_file(file),p.hash_file(comp))!=BASE_SHA[s]:
            raise ValueError('Original v1 data differs from the reviewed snapshot: '+s+'; review before making a comparison run.')
        if p.hash_file(file)!=manifest['splits'][s]['sha256']:
            raise ValueError('Original dataset hash mismatch: '+s)
        item=comp_manifest['splits'][s]
        if p.hash_file(comp)!=item['sha256'] or p.hash_file(file)!=item['source_sha256']:
            raise ValueError('Original composition hash mismatch: '+s)
        core[s]=p.validate_rows(p.read_json(file),cat);extras[s]=p.validate_rows(p.read_json(comp),cat)
        src_ids={r['id'] for r in core[s]}
        refs=comp_manifest['provenance'][s]
        if set(refs)!={r['id'] for r in extras[s]} or any(not set(v)<=src_ids for v in refs.values()):
            raise ValueError('Original composition provenance mismatch: '+s)
    protected=set(p.read_json(data/'protected_fingerprints.json')['hashes'])
    p.check_isolation({s:core[s]+extras[s] for s in SPLITS},protected)
    return p,cat,core,extras,manifest,comp_manifest,protected


def prepare_rows(source):
    p,cat,core,extras,manifest,comp_manifest,protected=source_contract(source)
    generated,prov,skipped_internal=generate()
    # Exact normalized collisions against ALL v1 partitions and official protected fingerprints.
    # Do not mine old test questions for training; use them only as a forbidden fingerprint set.
    seen_q={p.normalized(r['input']['question']) for s in SPLITS for r in core[s]+extras[s]}
    seen_ids={r['id'] for s in SPLITS for r in core[s]+extras[s]}
    seen_groups={r['group_id'] for s in SPLITS for r in core[s]+extras[s]}
    kept={s:[] for s in SPLITS};removed=[];kept_prov={}
    for s in SPLITS:
        for r in generated[s]:
            q=r['input']['question'];norm=p.normalized(q)
            reason=('normalized_duplicate' if norm in seen_q else 'protected_official_fingerprint' if p.fingerprint(q) in protected else 'row_id_collision' if r['id'] in seen_ids else 'group_id_collision' if r['group_id'] in seen_groups else '')
            if reason:
                removed.append({'id':r['id'],'split':s,'reason':reason});continue
            kept[s].append(r);kept_prov[r['id']]=prov[r['id']];seen_q.add(norm);seen_ids.add(r['id'])
    validate(kept,kept_prov)
    for s in SPLITS:p.validate_rows(kept[s],cat)
    merged={s:core[s]+kept[s]+extras[s] for s in SPLITS}
    isolation=p.check_isolation(merged,protected)
    # Never quietly lose a strategy or the targeted 3/4-way coverage.
    for s in SPLITS:
        c=new_coverage(kept[s]);orig=new_coverage(generated[s])
        if len(kept[s])<.95*len(generated[s]) or any(c['cardinality'].get(str(i),0)<.9*orig['cardinality'][str(i)] for i in (3,4)):
            raise ValueError('Too many collisions; review augmentation before training: '+s)
    audit={'reviewed_source_commit':SOURCE_COMMIT,'synthetic':True,'human_oracle_verified':False,
           'isolation':isolation,'internal_duplicate_candidates':skipped_internal,'dropped_source_collisions':removed,
           'original_hashes':{s:{'core':p.hash_file(source/'data'/f'{s}.json'),'composition':p.hash_file(source/'data'/f'composition_{s}.json')} for s in SPLITS},
           'splits':{s:{'original':p.coverage(core[s]+extras[s],cat),'added':p.coverage(kept[s],cat),'combined':p.coverage(merged[s],cat)} for s in SPLITS},
           'scope':'Primary ID selection only. Original v1 rows retained. Provenance metadata not passed to model.'}
    return p,cat,core,extras,manifest,comp_manifest,kept,kept_prov,audit
