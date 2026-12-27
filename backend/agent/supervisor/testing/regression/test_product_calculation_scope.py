"""A product calculation task is scoped to the product; policy benefits are a separate task."""
from agent.supervisor.planning.tasks.catalog_view import describe


def test_product_calculation_excludes_policy_benefits():
    commands = describe('product_based_calculation')['node_commands']
    fund, = [c for c in commands if c.get('agent') == 'fund']
    objective = fund['objective']
    assert '지정 상품의 만기·이자 계산만 수행' in objective
    assert '정책 지원금·혜택은 합산하지 않고' in objective
    # The scope precedes the quoted request, which may itself mention a policy.
    assert objective.index('정책 지원금·혜택') < objective.index('사용자 요청:')
