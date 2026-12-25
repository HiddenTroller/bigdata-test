"""Load the public 2020–2025 snapshot and verify its identity before analysis."""
import hashlib
from pathlib import Path
import sys

DATA = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[1])) / "data"
NAME = "소방청_화재현황_2020_2025.csv.gz"
DIGEST = "f17bc5dd9e1930ccd3c5507360ea3803770030a5ae27702b766b7250d11ffa56"


def dataset(root=DATA):
    target = root / NAME
    if not target.is_file():
        raise FileNotFoundError(f"원본 누락. data 폴더를 확인하세요. {NAME}")
    digest = hashlib.sha256()
    with target.open("rb") as source:
        for block in iter(lambda: source.read(1024*1024), b""):
            digest.update(block)
    if digest.hexdigest() != DIGEST:
        raise ValueError("원본 SHA-256 불일치. 기존 파일을 덮어쓰지 않습니다.")
    return target


if __name__ == "__main__":
    print(dataset())
