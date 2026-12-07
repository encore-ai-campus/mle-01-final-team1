"""Search selection keeps every grounded pick: an invalid item drops only itself."""
import unittest

from agent.node_agents.search.engine import MAX_REASON_CHARS, _validate_decision
from agent.node_agents.search.validation import validate_constraint_checks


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
        ok, _ = validate_constraint_checks(target, {'constraint_checks':checks[1:]}, spec, 'product')
        self.assertFalse(ok)

if __name__ == '__main__':
    unittest.main()
