"""공통 수치 타입, 연산 함수 등록, 원 단위 표시 및 입력 오류 처리."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, ROUND_HALF_UP, ROUND_CEILING, localcontext
from functools import wraps
from typing import Annotated, Any, Callable, Literal, get_type_hints, ClassVar

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, ValidationError

MAX_MONEY = 10**15
MAX_MONTHS = 600
D = Decimal


def decimal_number(value: Any) -> Decimal:
    if type(value) not in (int, float, str, Decimal):
        raise ValueError('숫자만 허용됩니다.')
    try:
        x = D(str(value))
    except Exception as exc:
        raise ValueError('유효한 십진수가 아닙니다.') from exc
    if not x.is_finite():
        raise ValueError('유한한 숫자만 허용됩니다.')
    return x

Money = Annotated[int, Field(strict=True, ge=0, le=MAX_MONEY)]
PositiveMoney = Annotated[int, Field(strict=True, gt=0, le=MAX_MONEY)]
SignedMoney = Annotated[int, Field(strict=True, ge=-MAX_MONEY, le=MAX_MONEY)]
Months = Annotated[int, Field(strict=True, ge=1, le=MAX_MONTHS)]
Rate = Annotated[Decimal, BeforeValidator(decimal_number), Field(ge=0, le=100)]


def strict_frequency(value: Any) -> Any:
    if type(value) is not int:
        raise ValueError('복리 주기는 정수여야 합니다.')
    return value


def strictly_true(value: Any) -> Any:
    if value is not True:
        raise ValueError('명시적 true 확인이 필요합니다.')
    return value


Compounds = Annotated[Literal[1, 2, 4, 12], BeforeValidator(strict_frequency)]
TrueOnly = Annotated[Literal[True], BeforeValidator(strictly_true)]


class Input(BaseModel):
    """입력 스키마는 각 도구 옆에 정의하며 null을 0으로 대체하지 않는다."""
    model_config = ConfigDict(extra='forbid', validate_default=True, frozen=True)
    # 필드가 다른 이름의 상담 진술값을 뜻할 때 선언한다(예: 예금 원금 = 예치 예정 금액).
    STATED_AS: ClassVar[dict[str, str]] = {}


def stated_key(schema, field: str) -> str:
    """The consultation fact a tool field means: its declared meaning, else the same name."""
    return (getattr(schema, 'STATED_AS', None) or {}).get(field, field)


class Blocked(ValueError):
    """추가 정보 또는 조건 확인이 필요해 연산을 중지한 상태."""
    def __init__(self, fields: list[str], reason: str, *, source: str = 'input'):
        super().__init__(reason)
        self.fields, self.reason, self.source = fields, reason, source


def won(x: Decimal | int) -> int:
    return int(D(x).quantize(D('1'), rounding=ROUND_HALF_UP))


def ceil_won(x: Decimal | int) -> int:
    return int(D(x).to_integral_value(rounding=ROUND_CEILING))


def pct(rate: Decimal) -> Decimal:
    return rate / 100


def json_value(x: Any) -> Any:
    """Decimal은 문자열로 직렬화하여 숨은 이진 부동소수점 손실을 피한다."""
    if isinstance(x, Decimal):
        return str(x)
    if isinstance(x, (date, datetime)):
        return x.isoformat()
    if isinstance(x, BaseModel):
        return json_value(x.model_dump())
    if isinstance(x, dict):
        return {str(k): json_value(v) for k, v in x.items()}
    if isinstance(x, (tuple, list)):
        return [json_value(v) for v in x]
    return x


@dataclass(frozen=True)
class ToolSpec:
    name: str
    group: str
    schema: type[Input]
    function: Callable
    description: str


def fund_tool(group: str):
    """함수 타입·Docstring이 등록 정보의 단일 원본이다. 외부 필수 필드 표가 없다."""
    def decorate(fn):
        model = get_type_hints(fn)['data']
        if not issubclass(model, Input):
            raise TypeError('data 인자는 Input 하위 모델이어야 합니다.')
        @wraps(fn)
        def run(data):
            if not isinstance(data, model):
                data = model.model_validate(data)
            with localcontext() as ctx:
                ctx.prec = 50
                return fn(data)
        run.fund_spec = ToolSpec(fn.__name__, group, model, run, fn.__doc__.strip())
        return run
    return decorate


def validate(spec: ToolSpec, values: dict) -> tuple[Input | None, list[dict]]:
    try:
        return spec.schema.model_validate(values), []
    except ValidationError as exc:
        return None, [{'field': '.'.join(map(str, e['loc'])) or 'input',
                       'reason': e['type'], 'source': 'input'}
                      for e in exc.errors(include_url=False, include_input=False, include_context=False)]
