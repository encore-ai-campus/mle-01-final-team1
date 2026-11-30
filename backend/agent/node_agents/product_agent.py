"""v1 import 호환용. 새 코드는 financial_product_agent 패키지를 사용한다."""
from .financial_product_agent import build_product_agent

__all__ = ["build_product_agent"]
