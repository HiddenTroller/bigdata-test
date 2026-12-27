"""원자료 세 개. 읽을 때마다 해시를 확인하고, 다르면 멈춘다.

- NAME:   소방청 화재현황 2020-2025년. 모든 분석의 바탕이다.
- DETAIL: 소방청_화재_20260831 (공공데이터포털). 2021년부터의 건축물 화재에 번진 범위·초기소화활동 같은 칸이 더 있다. 조사서번호로 잇는다.
- INFO:   소방청_화재 정보_20260831 (공공데이터포털). 2021년부터의 건축물 화재가 '상황종료'로 끝났는지, 소방대가 끄기 전에 꺼졌는지('자체진화')가 적힌
          진압결과. 나머지 칸은 NAME과 같아서 조사서번호와 진압결과만 남겼다.
"""

import hashlib
import sys
from pathlib import Path

DATA = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[1])) / "data"
NAME, DETAIL, INFO = "소방청_화재현황_2020_2025.csv.gz", "소방청_화재_20260831.csv.gz", "소방청_화재_정보_20260831.csv.gz"
DIGESTS = {
    NAME: "f17bc5dd9e1930ccd3c5507360ea3803770030a5ae27702b766b7250d11ffa56",
    DETAIL: "959d6fcac077a1b238e7824cd4f562bfe6f53309dceae014a283218c9cd3fa60",
    INFO: "8bf0e95c5883ed1be3f38ae4e69aa3ba7a6b79b3828c5261d3d8c2f6c4b06a02",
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
