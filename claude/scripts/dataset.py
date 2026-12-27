"""원자료 두 개. 읽을 때마다 해시를 확인하고, 받은 그대로가 아니면 멈춘다.

- NAME:   소방청 화재현황 2020-2025년. 모든 분석의 바탕이다.
- DETAIL: 소방청_화재_20260831 (공공데이터포털). 2021년부터의 건축물 화재에 번진 범위·초기소화활동 같은 칸이 더 있다. 조사서번호로 잇는다.
"""

import hashlib
import sys
from pathlib import Path

DATA = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[1])) / "data"
NAME, DETAIL = "소방청_화재현황_2020_2025.csv.gz", "소방청_화재_20260831.csv.gz"
DIGESTS = {
    NAME: "f17bc5dd9e1930ccd3c5507360ea3803770030a5ae27702b766b7250d11ffa56",
    DETAIL: "959d6fcac077a1b238e7824cd4f562bfe6f53309dceae014a283218c9cd3fa60",
}


def dataset(name: str = NAME, root: Path = DATA) -> Path:
    target = root / name
    if not target.is_file():
        raise FileNotFoundError(f"원자료가 없습니다. data 폴더를 확인하세요: {name}")
    if hashlib.sha256(target.read_bytes()).hexdigest() != DIGESTS[name]:
        raise ValueError(f"원자료가 받은 그대로가 아닙니다 (SHA-256 불일치): {name}")
    return target


if __name__ == "__main__":
    for name in DIGESTS:
        print(dataset(name))
