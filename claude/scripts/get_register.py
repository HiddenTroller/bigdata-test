"""건축물대장 표제부 전체 파일에서 분석에 쓰는 칸만 뽑는다. 주소, 지번, 건물 이름은 옮기지 않는다.

파일은 건축HUB의 '대용량 제공'(https://www.hub.go.kr/portal/opn/lps/idx-lgcpt-pvsn-srvc-list.do)에서 '건축물대장 표제부'의 전국 파일을
직접 받는다. 활용 목적을 적어야 해서 자동으로 받지 않는다. 압축을 풀지 않아도 되고, 받은 파일은 고치지 않는다.

실행: python scripts/get_register.py 받은파일.zip                →  out/건물요약.csv.gz   (약 10분)
      python scripts/link_buildings.py --register out/건물요약.csv.gz --emd out/읍면동
"""

from __future__ import annotations

import argparse
import csv
import gzip
import io
import sys
import zipfile
from collections.abc import Iterator
from pathlib import Path
from typing import IO

ROOT_DIR = Path(__file__).resolve().parent.parent
N_COLUMNS = 77  # 건축HUB 화면의 '설명'에 나온 칸 수
LEDGER_NAME, KIND, SGG, BJD, SUB, FOOTPRINT, AREA = 2, 3, 8, 9, 23, 26, 28
WALL, WALL_TEXT, USE, USE_TEXT, ROOF, ROOF_TEXT = 31, 33, 34, 36, 37, 39
HOMES, FAMILIES, UP, DOWN, LIFT, LIFT2, APPROVED, SEISMIC = 40, 41, 43, 44, 45, 46, 60, 75
HEADER = ("법정동", "대장종류", "부속", "용도", "용도글", "구조", "구조글", "지붕", "지붕글", "지상층", "지하층", "연면적", "건축면적", "승인년", "세대", "가구", "승강기", "내진")

# 사람이 적은 글에서 뽑는 낱말. '기타구조'처럼 코드로 알 수 없는 건물에만 쓴다. 여러 낱말이 있으면 앞의 것이 먼저다.
WALL_WORDS = (("샌드위치", "패널"), ("판넬", "패널"), ("패널", "패널"), ("비닐하우스", "비닐"), ("파이프", "파이프"), ("컨테이너", "컨테이너"), ("시멘트블", "블록"), ("블록", "블록"), ("블럭", "블록"), ("벽돌", "벽돌"), ("연와", "벽돌"), ("철골", "철골"), ("목조", "목조"), ("석조", "석조"))
ROOF_WORDS = (("샌드위치", "패널"), ("판넬", "패널"), ("패널", "패널"), ("칼라강판", "강판"), ("컬러강판", "강판"), ("칼라철판", "강판"), ("슬레이트", "슬레이트"), ("스레트", "슬레이트"), ("슬레트", "슬레이트"), ("기와", "기와"), ("슬라브", "슬라브"), ("슬래브", "슬라브"), ("스라브", "슬라브"), ("비닐", "비닐"), ("컨테이너", "컨테이너"))
USE_WORDS = (("음식점", "음식점"), ("노래연습", "노래"), ("고시원", "고시원"), ("소매점", "소매점"), ("사무소", "사무소"), ("학원", "학원"), ("의원", "의원"), ("다가구", "다가구"), ("다중주택", "다중주택"), ("아파트", "아파트"), ("다세대", "다세대"), ("연립", "연립"), ("기숙사", "기숙사"), ("축사", "축사"), ("온실", "온실"))


def word(text: str, table: tuple[tuple[str, str], ...]) -> str:
    text = text.replace(" ", "")
    return next((v for k, v in table if k in text), "")


def number(text: str, digits: int = 0) -> str:
    try:
        v = float(text)
    except ValueError:
        return ""
    if v < 0:
        return ""
    return f"{v:.{digits}f}".rstrip("0").rstrip(".") if digits and v else str(int(v))


def pick(c: list[str]) -> list[str]:
    """77칸 가운데 쓰는 칸만."""
    year = c[APPROVED].strip()[:4]
    lifts = sum(int(float(c[i])) for i in (LIFT, LIFT2) if c[i].strip().replace(".", "", 1).isdigit())
    return [
        c[SGG] + c[BJD], c[KIND], c[SUB], c[USE], word(c[USE_TEXT], USE_WORDS), c[WALL], word(c[WALL_TEXT], WALL_WORDS), c[ROOF], word(c[ROOF_TEXT], ROOF_WORDS),
        number(c[UP]), number(c[DOWN]), number(c[AREA], 1), number(c[FOOTPRINT], 1), year if year.isdigit() and year >= "1800" else "", number(c[HOMES]), number(c[FAMILIES]), str(lifts or ""), c[SEISMIC],
    ]


def is_register(line: str) -> bool:
    """표제부의 줄인가. 총괄표제부나 전유부는 칸 수가 다르다."""
    c = line.rstrip("\r\n").split("|")
    return len(c) == N_COLUMNS and c[LEDGER_NAME] in ("일반", "집합") and len(c[SGG]) == 5 and c[SGG].isdigit() and len(c[BJD]) == 5


def encoding_of(head: bytes) -> str:
    try:
        head[: head.rfind(b"\n") + 1].decode("utf-8")
        return "utf-8"
    except UnicodeDecodeError:
        return "cp949"


def open_table(path: Path) -> Iterator[tuple[IO[bytes], bytes]]:
    """(흐름, 앞부분). 압축 파일이면 큰 것부터 하나씩."""
    if zipfile.is_zipfile(path):
        with zipfile.ZipFile(path) as z:
            for info in sorted(z.infolist(), key=lambda i: -i.file_size):
                with z.open(info) as f:
                    head = f.read(1 << 20)
                with z.open(info) as f:
                    yield f, head
    else:
        with path.open("rb") as f:
            head = f.read(1 << 20)
            f.seek(0)
            yield f, head


def convert(path: Path, out: Path) -> tuple[int, int]:
    """(옮긴 건물 수, 모양이 달라 버린 줄 수)"""
    for stream, head in open_table(path):
        encoding = encoding_of(head)
        if not is_register(head.decode(encoding, "replace").split("\n")[0]):
            continue
        n = bad = 0
        part = out.with_suffix(".part")
        with gzip.open(part, "wt", encoding="utf-8", newline="", compresslevel=5) as g:
            w = csv.writer(g, lineterminator="\n")
            w.writerow(HEADER)
            for raw in io.BufferedReader(stream, 1 << 20):  # type: ignore[type-var]
                c = raw.decode(encoding, "replace").rstrip("\r\n").split("|")
                if len(c) != N_COLUMNS:
                    bad += 1
                    continue
                w.writerow(pick(c))
                n += 1
                if n % 1_000_000 == 0:
                    print(f"  {n:,}동", flush=True)
        if bad > 0.02 * max(n, 1):
            part.unlink()
            sys.exit(f"파일의 모양이 다릅니다 (맞는 줄 {n:,}, 다른 줄 {bad:,}).")
        part.replace(out)
        return n, bad
    sys.exit(f"{path.name}에서 건축물대장 표제부를 찾지 못했습니다. 총괄표제부나 전유부가 아닌지 확인하세요.")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("file", type=Path, help="건축HUB에서 받은 파일 (zip 또는 txt)")
    ap.add_argument("--out", type=Path, default=ROOT_DIR / "out" / "건물요약.csv.gz")
    args = ap.parse_args()
    args.out.parent.mkdir(parents=True, exist_ok=True)
    n, bad = convert(args.file, args.out)
    print(f"저장: {args.out} (건물 {n:,}동, 버린 줄 {bad:,})")


if __name__ == "__main__":
    main()
