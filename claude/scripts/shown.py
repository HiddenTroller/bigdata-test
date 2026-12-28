"""문서에 적는 숫자를 보고서 화면(JavaScript의 toFixed)과 똑같이 반올림한다.

파이썬의 서식은 딱 가운데 값을 짝수 쪽으로 보낸다. 0.8125를 셋째 자리까지 적으면 0.812인데 화면에는 0.813으로 나와, 같은 값이 문서와 보고서에
다르게 적힌다. 결과 파일을 load로 읽으면 그 안의 소수도, 그것으로 계산한 값도 화면처럼 반올림된다.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from decimal import ROUND_HALF_UP, Decimal, localcontext
from typing import Any

from scripts.fire_data import DATA_DIR

_ROUNDED = re.compile(r"\.\d+[f%]$")


def _keep(name: str) -> Callable[..., Any]:
    """계산한 결과도 Shown으로 남는 셈."""
    plain = getattr(float, name)

    def method(self: float, *other: Any) -> Any:
        result = plain(self, *other)
        return Shown(result) if isinstance(result, float) else result

    return method


class Shown(float):
    __add__, __radd__, __sub__, __rsub__ = map(_keep, ("__add__", "__radd__", "__sub__", "__rsub__"))
    __mul__, __rmul__, __truediv__, __rtruediv__ = map(_keep, ("__mul__", "__rmul__", "__truediv__", "__rtruediv__"))
    __neg__, __abs__ = map(_keep, ("__neg__", "__abs__"))

    def __format__(self, spec: str) -> str:
        if not _ROUNDED.search(spec):
            return format(float(self), spec)
        with localcontext() as context:
            context.rounding = ROUND_HALF_UP
            return format(Decimal(self), spec)


def load(name: str) -> Any:
    """data/의 결과 파일. 소수를 Shown으로 읽는다."""
    return json.loads((DATA_DIR / name).read_text(encoding="utf-8"), parse_float=Shown)


def num(value: float, spec: str) -> str:
    return format(Shown(value), spec)


def pct(value: float, digits: int = 1) -> str:
    return f"{num(100 * value, f'.{digits}f')}%"


def ro(value: str) -> str:
    """숫자 뒤의 '로'. 영·삼·육으로 끝나면 '으로'."""
    return value + ("으로" if value[-1] in "036" else "로")
