"""One public policy for catalog observations and current execution status."""
from __future__ import annotations


def candidate_status_sentence(context):
    policy = context.get('agent') == 'policy'
    eligibility = '지원 자격' if policy else '가입·신청 자격'
    availability = '운영·모집 여부' if policy else '판매·모집 여부'
    matched = context.get('eligibility', {}).get('status') == 'eligible'
    listed = context.get('availability') == 'active'
    if matched:
        lead = f'자료상 {eligibility} 조건과 일치합니다.'
    else:
        lead = f'{eligibility}은 자료만으로 확인되지 않습니다.'
    # An active flag establishes a catalog candidate, not a current live
    # availability check. Even a match does not prove personal acceptance.
    if listed:
        lead += ' 조회 자료에 검토 후보로 표시되지만'
    else:
        lead += ' 현재 상태는 자료만으로 확정할 수 없어'
    return f'{lead} 실제 자격과 현재 {availability}는 공식 안내에서 별도 확인이 필요합니다.'


def candidate_claim_limitation(context, claim):
    policy = context.get('agent') == 'policy'
    if claim in ('판매중', '모집중', '운영중'):
        target = '현재 운영 여부와 신청·모집 상태' if policy else '현재 판매·모집 여부'
        return f'의 {target}는 공식 안내에서 별도 확인해야 합니다'
    if claim in ('수급가능', '지원금수령가능', '혜택수령가능'):
        return ('의 실제 지원 자격과 지급 가능 여부는 별도 확인해야 합니다' if policy
                else '의 실제 가입 자격과 혜택 적용 여부는 별도 확인해야 합니다')
    if claim in ('지원자격충족', '가입자격충족', '지원대상'):
        kind = '지원' if policy else '가입'
        if context.get('eligibility', {}).get('status') == 'eligible' and ((claim.startswith('지원')) == policy):
            return f'은 자료상 {kind} 자격 조건과 일치하지만 실제 {kind} 자격은 별도 확인해야 합니다'
        return f'의 실제 {kind} 자격은 별도 확인해야 합니다'
    return '의 ' + ('신청 자격과 운영·모집 여부' if policy else '가입 자격과 판매 여부') + '는 별도 확인해야 합니다'
