"""Search keeps every grounded record: an invalid hit, fact or pick drops only itself."""
import unittest

from agent.node_agents.search.engine import MAX_REASON_CHARS, _validate_decision, _validate_hits
from agent.node_agents.search.validation import validate_constraint_checks, validate_facts
from agent.contracts.search_spec import normalize_spec


def hit(sid, status='eligible'):
    return {'source_id':sid,'evidence_refs':[f'src|{sid}|rate'],'eligibility':{'status':status}}


HITS = {sid:hit(sid) for sid in ('a','b')} | {'x':hit('x','ineligible')}


def pick(sid, reason='조건이 맞습니다', **extra):
    return {'source_id':sid,'reason':reason,**extra}


class SelectionToleranceTests(unittest.TestCase):
    def validate(self, selected, mode='recommendations'):
        decision = {'mode':mode,'selected':selected,'needed_fields':[]}
        return _validate_decision(decision, HITS, len(HITS), 'product', {})

    def test_invalid_items_are_dropped_individually(self):
        mode, selected, needed, dropped = self.validate([
            pick('a'), pick('a'), pick('unknown'), pick('x'), 'broken',
            pick('b', review_checks=[{'condition':'근거 없음','evidence_ref':'src|other|rate'}])])
        self.assertEqual((mode, [x['source_id'] for x in selected], needed), ('recommendations', ['a'], []))
        self.assertEqual(dropped, 5)

    def test_long_reason_is_truncated_not_rejected(self):
        _, selected, _, dropped = self.validate([pick('a', reason='가'*(MAX_REASON_CHARS+50))])
        self.assertEqual((len(selected[0]['reason']), selected[0]['reason'][-1], dropped), (MAX_REASON_CHARS, '…', 0))

    def test_mode_contract_stays_strict(self):
        for bad in ([pick('unknown')], []):
            with self.assertRaises(ValueError):
                self.validate(bad)
        with self.assertRaises(ValueError):
            self.validate([pick('a')], mode='no_match')

    def test_constraint_quotes_tolerate_whitespace_and_skip_ungrounded(self):
        ref = 'src|a|terms'
        found = {'evidence_ref':ref,'text':'무주택 청년  대상\n(연소득 5천만원 이하)'}
        target = {'key_attributes':{},'review_text':[found]}
        spec = {'review_constraints':[{'kind':'text','value':'무주택','required':True},
                                      {'kind':'text','value':'소득','required':False}]}
        checks = [{'index':0,'status':'matched','quote':'무주택 청년 대상 (연소득','evidence_ref':ref},
                  {'index':1,'status':'matched','quote':'없는 문구','evidence_ref':ref},
                  {'index':0,'status':'matched','quote':'중복','evidence_ref':ref}, 'broken']
        ok, notes = validate_constraint_checks(target, {'constraint_checks':checks}, spec, 'product')
        # Whitespace-normalized quote grounds the required check; the ungrounded one stays 'unknown'.
        self.assertTrue(ok)
        self.assertEqual(notes, ['텍스트 조건 검토: text / 소득 (unknown)'])
        # An ungrounded required check stays 'unknown': conditional (needs_check note), not excluded.
        ok, notes = validate_constraint_checks(target, {'constraint_checks':checks[1:]}, spec, 'product')
        self.assertTrue(ok)
        self.assertIn('필수 조건 확인 필요: 무주택', notes)
        # Contrary evidence still excludes the candidate.
        contrary = [{'index':0,'status':'not_matched','quote':'','evidence_ref':ref}]
        ok, _ = validate_constraint_checks(target, {'constraint_checks':contrary}, spec, 'product')
        self.assertFalse(ok)

def source_hit(sid, **extra):
    return {'domain':'product','source_id':sid,'name':'적금 '+sid,'category':'savings','key_attributes':{},
            'evidence_refs':[f'src|{sid}'],'availability':'active','conditions':[],'conditions_complete':True,**extra}


def catalog_fact(pid, value, **extra):
    return {'fact_id':f'product_id:{pid}:product_name:{value}','entity_ref':{'kind':'product_id','id':pid},'field':'product_name',
            'status':'verified','value':value,'source_kind':'catalog','evidence_ref':f'src|{pid}','target_name':'푸른 적금',**extra}


class RetrievalToleranceTests(unittest.TestCase):
    def test_bad_hits_are_dropped_individually(self):
        raw = [source_hit('a'), source_hit('a'), source_hit('b', evidence_refs=[]), {'domain':'policy'},
               source_hit('c', official_url='javascript:alert(1)')]
        hits, dropped = _validate_hits(raw, 'product', 10)
        self.assertEqual([h['source_id'] for h in hits], ['a', 'c'])
        self.assertEqual(dropped, 3)
        self.assertNotIn('official_url', hits[1])  # unsafe link withheld, record kept
        with self.assertRaises(ValueError):
            _validate_hits(raw, 'product', 2)  # pool-level contract stays strict

    def test_bad_facts_are_dropped_and_conflicts_marked(self):
        spec = normalize_spec('product', {'mode':'facts','targets':[{'kind':'product_name','name':'푸른 적금'}],'fact_fields':['product_name']})
        good = catalog_fact('p1', '푸른 적금')
        forged = catalog_fact('p2', '푸른 적금', source_kind='policy_record')
        self.assertEqual(validate_facts([good, forged], spec, {}, 'product'), [good])
        conflict = validate_facts([good, catalog_fact('p1', '파란 적금')], spec, {}, 'product')
        self.assertEqual([(f['status'], f['value']) for f in conflict], [('conflicting', None)])


if __name__ == '__main__':
    unittest.main()
