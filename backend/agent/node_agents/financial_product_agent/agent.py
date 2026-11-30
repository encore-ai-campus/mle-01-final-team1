"""이전 import 호환 모듈. 실제 본체는 financial_product_agent_main.py."""
from .financial_product_agent_main import build_product_agent, build_financial_product_agent

__all__ = ['build_product_agent', 'build_financial_product_agent']
