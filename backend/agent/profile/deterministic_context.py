"""Whole-utterance proof for explicit actual self statements.

This is deliberately not a general classifier. Full grammar coverage, an exact
matching rule candidate and verified rule evidence must all hold. Unknown tails,
another field/value, unresolved income, questions and mixed contexts defer to LLM.
Nothing here filters candidates by consultation requirements or allowed_fields.
"""
from copy import deepcopy
import re

from agent.consultation.amounts import MONEY
from agent.profile.natural_language_facts import KOREAN_NUMBER
from agent.profile.information_normalizer import (
    normalize_value, normalize_extracted_information, SIDO_ALIASES,
)
from agent.profile.information_fields import resolve_information_field
from agent.profile.evidence_validation import verify_normalized_information
from agent.supervisor.contracts import SupervisorContractError


_END = r"\s*(?:입니다|이에요|예요)[.!。]?"
_NUMBER = rf"(?:[0-9]{{1,3}}|{KOREAN_NUMBER})"
_REGION = '(?:' + '|'.join(sorted(set(SIDO_ALIASES)|set(SIDO_ALIASES.values()),key=len,reverse=True)) + ')'
_EMPLOYMENT = r"(?:직장인|자영업자|취준생|취업준비생|학생|대학생|대학원생|무직)"
_GRAMMAR = (
    ('basic_profile.age', re.compile(rf"(?:저는\s*(?:만\s*)?|(?:제|저의)\s*(?:만\s*)?나이는\s*(?:만\s*)?)(?P<v>{_NUMBER})\s*(?:세|살)"+_END)),
    ('basic_profile.employment_status', re.compile(rf"저는\s*(?P<v>{_EMPLOYMENT})"+_END)),
    ('basic_profile.region_sido', re.compile(rf"저는\s*(?P<v>{_REGION})에\s*(?:살고\s*있습니다|살고\s*있어요|거주합니다|거주하고\s*있습니다)[.!。]?")),
    ('basic_profile.household_size', re.compile(rf"(?:제|저의)\s*가구원\s*수는\s*(?:저|본인)(?:를|을)?\s*포함(?:해|하여|한)?\s*(?P<v>{_NUMBER})\s*명"+_END)),
    ('financial_profile.monthly_net_income_krw', re.compile(rf"(?:제|저의)\s*(?:세후\s*월급|월\s*실수령액)은\s*(?P<v>{MONEY})"+_END)),
    ('financial_profile.annual_gross_income_krw', re.compile(rf"(?:제|저의)\s*세전\s*연봉은\s*(?P<v>{MONEY})"+_END)),
    ('financial_profile.reported_monthly_savings_capacity_krw', re.compile(rf"(?:제|저의)\s*(?:월\s*저축\s*가능액|매월\s*저축\s*가능\s*금액)은\s*(?P<v>{MONEY})"+_END)),
)


def simple_statement_proof(user_text, extraction, *, turn_id):
    """Return request-local normalized/evidence results, or None to defer."""
    if (not isinstance(user_text,str) or len(user_text)>256
            or extraction.get('status')!='completed'
            or not extraction.get('information')
            or extraction.get('unresolved_candidates')):
        return None
    items = extraction['information']
    if len(items) > 1:
        # Require a bijection: each independent sentence proves one distinct
        # field, using the original rule output. Never split mixed clauses.
        parts = re.split(r'(?<=[.!。])\s+', user_text.strip())
        if len(parts) != len(items) or len(parts) > 4:
            return None
        proofs, fields = [], set()
        for item in items:
            quote = item.get('quote')
            matching = [part for part in parts if quote and quote in part]
            if len(matching) != 1:
                return None
            part = matching[0]
            proof = simple_statement_proof(part, {**extraction, 'information': [item]}, turn_id=turn_id)
            if not proof:
                return None
            field = resolve_information_field(item['field'])['field']
            if field in fields:
                return None
            fields.add(field)
            parts.remove(part)
            proofs.append(proof)
        return {'normalized': [p['normalized'][0] for p in proofs],
                'evidence': [p['evidence'][0] for p in proofs],
                'response': {'classifications': [
                    {**p['response']['classifications'][0], 'candidate_id': f'c{i}'}
                    for i, p in enumerate(proofs, 1)]}}
    found = next(((field,match) for field,pattern in _GRAMMAR
                  if (match:=pattern.fullmatch(user_text.strip()))),None)
    if found is None:
        return None
    field, match = found
    try:
        expected = normalize_value(field,match['v'])
        for item in extraction['information']:
            if (item['method']!='rule'
                    or resolve_information_field(item['field'])['field']!=field
                    or item.get('scope',{'scope_type':'global'})!={'scope_type':'global'}):
                return None
        normalized = normalize_extracted_information(extraction,user_text=user_text,turn_id=turn_id)
        if any(x['status']!='extracted' or type(x['value']) is not type(expected)
               or x['value']!=expected for x in normalized):
            return None
        evidence = verify_normalized_information(normalized,user_text=user_text,turn_id=turn_id)
        if any(e!={'status':'verified','reason':'rule_evidence_matched'} for e in evidence):
            return None
    except (ValueError,SupervisorContractError):
        return None
    labels = {'subject':'self','context':'actual','assertion':'statement'}
    normalized = [{**deepcopy(x),**labels} for x in normalized]
    return {'normalized':normalized,'evidence':evidence,'response':{'classifications':[
        {'candidate_id':f'c{i}',**labels} for i in range(1,len(normalized)+1)]}}
