"""Financial node command recipes: control."""

def recipe_general(b, tid, question, facts, v, term, h, amount, name, monthly, context, ctext):
    b.extra['control_action']={'general':'compose_general','context_correction':'load_verified_prior_advice_then_explain','profile_update':'prepare_profile_change_then_approval','custom':'adaptive_planning_required'}[tid]
    if tid=='context_correction':b.checks+=['이전 상담의 실제 근거와 실행 결과 복원','정책 지원금과 상품 만기금 분리','새 상품 검색으로 오해 정정을 대체하지 않음']


def recipe_public_rate(b, tid, question, facts, v, term, h, amount, name, monthly, context, ctext):
    from agent.supervisor.planning.tasks.command_policy import explicit_rate_sort, explicit_term, public_count
    kinds = [kind for word, kind in (('예금','deposit'), ('적금','savings')) if word in question]
    if len(kinds) != 1:
        b.extra['control_action'] = 'explicit_public_product_type_required'
        return
    b.product('rate_search', kinds[0], explicit_term(question), public_count(question),
              sort=explicit_rate_sort(question),
              objective='요청한 공개 공시금리 및 상품 조건 조회. 명시되지 않은 금리 기준은 전문 Agent가 해석. 사용자 요청: ' + question)


