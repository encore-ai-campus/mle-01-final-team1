"""금융 연산 모듈. 새 모듈은 아래 import만 추가하면 함수의 스키마로 자동 탐색된다."""
from . import diagnosis, deposits, loans, benefits, goals, projection, consultation, scoped_finance
from ..runtime.core import ToolSpec


def discover_tools() -> dict[str, ToolSpec]:
    specs={}
    for module in (diagnosis,deposits,loans,benefits,goals,projection,consultation,scoped_finance):
        for obj in vars(module).values():
            spec=getattr(obj,'fund_spec',None)
            if spec and getattr(obj,'__module__',None)==module.__name__:
                if spec.name in specs: raise RuntimeError('중복 도구 이름: '+spec.name)
                specs[spec.name]=spec
    return specs
